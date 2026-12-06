import hashlib
import json
import os
import re
import shutil
import time
from shutil import which
from subprocess import call

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError

from npm_mjs import signals
from npm_mjs.package_discovery import get_package_dirs
from npm_mjs.paths import SETTINGS_PATHS
from npm_mjs.paths import TRANSPILE_CACHE_PATH
from npm_mjs.tools import get_last_run
from npm_mjs.tools import set_last_run


def _yaml_scalar(value):
    """Render a YAML scalar that pnpm-workspace.yaml can read back.

    Quoting avoids surprises with strings such as ``^1.0.0`` and
    ``*@fiduswriter*``.
    """
    return json.dumps(str(value))


def _render_public_hoist_pattern_block(patterns):
    lines = ["publicHoistPattern:"]
    for pattern in patterns:
        lines.append("  - %s" % _yaml_scalar(pattern))
    return lines


def _render_overrides_block(overrides):
    lines = ["overrides:"]
    for name, version in sorted(overrides.items()):
        lines.append(f"  {_yaml_scalar(name)}: {_yaml_scalar(version)}")
    return lines


def _top_level_key_range(lines, key):
    """Return the start/end line indices of one top-level YAML key."""
    key_line = re.compile(r"^%s\s*:" % re.escape(key))
    start = None
    for index, line in enumerate(lines):
        if key_line.match(line):
            start = index
            break
    if start is None:
        return None

    end = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith((" ", "\t")) and ":" in line:
            end = index
            break
    return start, end


def _replace_or_append_top_level(workspace_path, key, block_lines, insert_before=None):
    """Replace one top-level pnpm-workspace key while preserving the rest."""
    if os.path.exists(workspace_path):
        with open(workspace_path) as f:
            lines = f.read().splitlines()
    else:
        lines = []

    existing_range = _top_level_key_range(lines, key)
    if existing_range is not None:
        existing_start, existing_end = existing_range
        lines[existing_start:existing_end] = block_lines
    else:
        insert_index = len(lines)
        if insert_before is not None:
            before_range = _top_level_key_range(lines, insert_before)
            if before_range is not None:
                insert_index = before_range[0]

        if lines and lines[-1].strip():
            lines.append("")
        lines[insert_index:insert_index] = block_lines

    os.makedirs(os.path.dirname(workspace_path), exist_ok=True)
    with open(workspace_path, "w") as f:
        f.write("\n".join(lines) + "\n")


def _pnpm_workspace_overrides():
    """Collect pnpm overrides from Django settings and merged package.json.

    pnpm >= 11 only reads settings such as ``overrides`` from
    pnpm-workspace.yaml, but Fidus Writer apps keep the overrides next to
    their JavaScript dependencies in package.json5 files. Read the merged
    generated manifest here and translate the values into the workspace file.
    """
    overrides = {}
    overrides.update(getattr(settings, "NPM_MJS_PNPM_OVERRIDES", None) or {})

    package_path = os.path.join(TRANSPILE_CACHE_PATH, "package.json")
    if os.path.exists(package_path):
        try:
            with open(package_path, encoding="utf-8") as f:
                package = json.load(f)
        except json.JSONDecodeError:
            package = {}
        overrides.update((package.get("pnpm", {}) or {}).get("overrides", {}) or {})

    return {str(key): str(value) for key, value in overrides.items()}


def _strip_generated_pnpm_field():
    """Remove the package.json pnpm field after it has been translated.

    pnpm >= 11 ignores that field and warns about it. Apps declare their
    overrides in package.json5 files because they live next to the
    dependencies they affect; npm_install moves those settings to
    pnpm-workspace.yaml before invoking pnpm.
    """
    package_path = os.path.join(TRANSPILE_CACHE_PATH, "package.json")
    if not os.path.exists(package_path):
        return
    try:
        with open(package_path, encoding="utf-8") as f:
            package = json.load(f)
    except json.JSONDecodeError:
        return
    if "pnpm" not in package:
        return
    del package["pnpm"]
    with open(package_path, "w", encoding="utf-8") as f:
        json.dump(package, f)


def _write_pnpm_workspace_config(workspace_path, hoist_patterns, overrides):
    """Write the pnpm settings that must live in pnpm-workspace.yaml.

    Unrelated keys in an existing workspace file are preserved.
    """
    if hoist_patterns:
        _replace_or_append_top_level(
            workspace_path,
            "publicHoistPattern",
            _render_public_hoist_pattern_block(hoist_patterns),
        )
    if overrides:
        _replace_or_append_top_level(
            workspace_path,
            "overrides",
            _render_overrides_block(overrides),
            insert_before="publicHoistPattern",
        )


def get_package_hash():
    """Generate a hash of all package.json files"""
    hash_md5 = hashlib.md5()
    for package_dir in get_package_dirs():
        for filename in ["package.json", "package.json5"]:
            filepath = os.path.join(package_dir, filename)
            if os.path.exists(filepath):
                with open(filepath, "rb") as f:
                    hash_md5.update(f.read())
    return hash_md5.hexdigest()


def install_npm(force, stdout, post_npm_signal=True):
    change_times = [0]
    for path in SETTINGS_PATHS:
        change_times.append(os.path.getmtime(path))
    settings_change = max(change_times)
    package_hash = get_package_hash()
    cache_file = os.path.join(TRANSPILE_CACHE_PATH, "package_hash.json")

    if os.path.exists(cache_file):
        with open(cache_file) as f:
            cached_hash = json.load(f).get("hash")
    else:
        cached_hash = None

    npm_install = False
    if (
        settings_change > get_last_run("npm_install")
        or package_hash != cached_hash
        or force
    ):
        stdout.write("Installing pnpm dependencies...")
        os.makedirs(TRANSPILE_CACHE_PATH, exist_ok=True)
        set_last_run("npm_install", int(round(time.time())))
        call_command("create_package_json")

        # Write pnpm-workspace.yaml. Unlike .npmrc, this file is read by pnpm,
        # and pnpm >= 11 requires settings such as publicHoistPattern and
        # overrides to live here rather than in the package.json "pnpm" field.
        workspace_path = os.path.join(TRANSPILE_CACHE_PATH, "pnpm-workspace.yaml")
        hoist_patterns = getattr(settings, "NPM_MJS_PUBLIC_HOIST_PATTERNS", None)
        overrides = _pnpm_workspace_overrides()
        if hoist_patterns or overrides:
            _write_pnpm_workspace_config(workspace_path, hoist_patterns, overrides)
        _strip_generated_pnpm_field()

        stdout.write("Installing dependencies...")
        node_modules_path = os.path.join(TRANSPILE_CACHE_PATH, "node_modules")
        if os.path.exists(node_modules_path):
            shutil.rmtree(node_modules_path, ignore_errors=True)
        env = os.environ.copy()
        env["CI"] = "true"
        pnpm_args = [
            "install",
            "--config.strict-dep-builds=false",
            "--config.minimumReleaseAge=0",
        ]
        if which("pnpm"):
            returncode = call(["pnpm"] + pnpm_args, cwd=TRANSPILE_CACHE_PATH, env=env)
        else:
            returncode = call(
                ["npx", "-y", "pnpm"] + pnpm_args,
                cwd=TRANSPILE_CACHE_PATH,
                env=env,
            )
        if returncode != 0:
            lockfile_path = os.path.join(TRANSPILE_CACHE_PATH, "pnpm-lock.yaml")
            if os.path.exists(lockfile_path):
                stdout.write(
                    "pnpm install failed, removing outdated lockfile and retrying...",
                )
                os.remove(lockfile_path)
                # Clear the hash cache so a later run doesn't skip install
                if os.path.exists(cache_file):
                    os.remove(cache_file)
                if which("pnpm"):
                    returncode = call(
                        ["pnpm"] + pnpm_args,
                        cwd=TRANSPILE_CACHE_PATH,
                        env=env,
                    )
                else:
                    returncode = call(
                        ["npx", "-y", "pnpm"] + pnpm_args,
                        cwd=TRANSPILE_CACHE_PATH,
                        env=env,
                    )
            if returncode != 0:
                raise CommandError(
                    "pnpm install failed with exit code %d. "
                    "If you see an ENOTEMPTY error, try clearing the npx cache: "
                    "rm -rf ~/.npm/_npx/" % returncode,
                )

        # Update cache
        with open(cache_file, "w") as f:
            json.dump({"hash": package_hash}, f)

        if post_npm_signal:
            signals.post_npm_install.send(sender=None)
        npm_install = True
    else:
        stdout.write("No changes detected, skipping pnpm install.")

    return npm_install


class Command(BaseCommand):
    help = "Run npm install on package.json files in app folders."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            dest="force",
            default=False,
            help="Force npm install even if no change is detected.",
        )

        parser.add_argument(
            "--nosignal",
            action="store_false",
            dest="post_npm_signal",
            default=True,
            help="Send a signal after finishing npm install.",
        )

    def handle(self, *args, **options):
        install_npm(options["force"], self.stdout, options["post_npm_signal"])
