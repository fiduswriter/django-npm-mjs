"""Tests for the transpile command's source file discovery."""

import os
import tempfile
import unittest

from npm_mjs.management.commands.transpile import copy_missing_source_maps
from npm_mjs.management.commands.transpile import get_mainfiles
from npm_mjs.management.commands.transpile import get_source_files


class TestSourceFileDiscovery(unittest.TestCase):
    def test_get_source_files_finds_js_and_ts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            assets_js = os.path.join(tmpdir, "assets", "js")
            os.makedirs(os.path.join(assets_js, "modules", "doc"))

            expected = {
                os.path.join(assets_js, "index.mjs"),
                os.path.join(assets_js, "plain.js"),
                os.path.join(assets_js, "modules", "doc", "editor.ts"),
                os.path.join(assets_js, "modules", "doc", "component.tsx"),
            }
            for path in expected:
                with open(path, "w") as f:
                    f.write("")

            # Files that must not be discovered.
            ignored = {
                os.path.join(assets_js, "data.json"),
                os.path.join(assets_js, "styles.css"),
                os.path.join(assets_js, "modules", "doc", "README.md"),
            }
            for path in ignored:
                with open(path, "w") as f:
                    f.write("")

            found = set(get_source_files(tmpdir))

            self.assertTrue(expected.issubset(found))
            self.assertFalse(ignored & found)

    def test_get_source_files_in_assets_ts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            assets_ts = os.path.join(tmpdir, "assets", "ts")
            os.makedirs(os.path.join(assets_ts, "modules"))

            expected = {
                os.path.join(assets_ts, "index.ts"),
                os.path.join(assets_ts, "modules", "helper.tsx"),
            }
            for path in expected:
                with open(path, "w") as f:
                    f.write("")

            found = set(get_source_files(tmpdir))
            self.assertTrue(expected.issubset(found))

    def test_get_mainfiles_only_mjs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            assets_js = os.path.join(tmpdir, "assets", "js")
            os.makedirs(os.path.join(assets_js, "nested"))

            entries = [
                os.path.join(assets_js, "app.mjs"),
                os.path.join(assets_js, "nested", "worker.mjs"),
            ]
            for path in entries:
                with open(path, "w") as f:
                    f.write("")
            # .ts modules must not become entry points.
            with open(os.path.join(assets_js, "types.ts"), "w") as f:
                f.write("")

            found = set(get_mainfiles(tmpdir))
            self.assertEqual(found, set(entries))


class TestCopyMissingSourceMaps(unittest.TestCase):
    def test_copies_mjs_map_referenced_by_bundle(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = os.path.join(tmpdir, "cache")
            out_dir = os.path.join(tmpdir, "out")
            fontkit_dir = os.path.join(cache_path, "node_modules", "fontkit", "dist")
            os.makedirs(fontkit_dir)
            os.makedirs(out_dir)

            map_path = os.path.join(fontkit_dir, "browser-module.mjs.map")
            with open(map_path, "w") as f:
                f.write('{"version": 3}')
            js_path = os.path.join(out_dir, "app.js")
            with open(js_path, "w") as f:
                f.write(
                    "console.log(1);\n//# sourceMappingURL=browser-module.mjs.map\n",
                )

            copy_missing_source_maps(out_dir, cache_path)

            copied = os.path.join(out_dir, "browser-module.mjs.map")
            self.assertTrue(os.path.isfile(copied))
            with open(copied) as f:
                self.assertEqual(f.read(), '{"version": 3}')

    def test_does_not_copy_conflicting_maps(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = os.path.join(tmpdir, "cache")
            out_dir = os.path.join(tmpdir, "out")
            os.makedirs(out_dir)
            for pkg, content in (("a", '{"a": 1}'), ("b", '{"b": 2}')):
                pkg_dir = os.path.join(cache_path, "node_modules", pkg)
                os.makedirs(pkg_dir)
                with open(os.path.join(pkg_dir, "index.mjs.map"), "w") as f:
                    f.write(content)
            js_path = os.path.join(out_dir, "app.js")
            with open(js_path, "w") as f:
                f.write("//# sourceMappingURL=index.mjs.map\n")

            copy_missing_source_maps(out_dir, cache_path)

            self.assertFalse(os.path.exists(os.path.join(out_dir, "index.mjs.map")))
            with open(js_path) as f:
                self.assertNotIn("sourceMappingURL", f.read())

    def test_keeps_existing_rspack_map_reference(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = os.path.join(tmpdir, "cache")
            out_dir = os.path.join(tmpdir, "out")
            os.makedirs(os.path.join(cache_path, "node_modules"))
            os.makedirs(out_dir)
            with open(os.path.join(out_dir, "app.js.map"), "w") as f:
                f.write('{"version":3}')
            js_path = os.path.join(out_dir, "app.js")
            with open(js_path, "w") as f:
                f.write("console.log(1);\n//# sourceMappingURL=app.js.map\n")

            copy_missing_source_maps(out_dir, cache_path)

            with open(js_path) as f:
                self.assertIn("sourceMappingURL=app.js.map", f.read())


if __name__ == "__main__":
    unittest.main()
