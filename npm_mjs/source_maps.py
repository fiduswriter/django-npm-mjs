"""Helpers for third-party source maps referenced by generated bundles."""

import os
import re
import shutil

SOURCE_MAP_RE = re.compile(r"//# sourceMappingURL=(\S+)")
SOURCE_MAP_LINE_RE = re.compile(r"^[ \t]*//# sourceMappingURL=[^\r\n]*\r?\n?", re.M)


def _all_files_identical(paths):
    """Return True if all files at the given paths have identical content."""
    with open(paths[0], "rb") as first_file:
        first_content = first_file.read()
    for path in paths[1:]:
        with open(path, "rb") as other_file:
            if other_file.read() != first_content:
                return False
    return True


def _resolve_map(map_filename, available_maps):
    """Return a single source map path to use, or None."""
    sources = available_maps.get(map_filename, [])
    if len(sources) == 1:
        return sources[0]
    if len(sources) > 1 and _all_files_identical(sources):
        return sources[0]
    return None


def copy_missing_source_maps(out_dir, cache_path):
    """Copy source maps referenced by generated JS files from node_modules.

    Third-party bundles may carry their original sourceMappingURL comments
    into rspack output chunks, but rspack does not copy the referenced .map
    files. This makes unambiguous maps available next to the generated JS so
    that static file servers and collectstatic can find them.

    References that cannot be resolved (e.g. generic names such as
    module.mjs.map or bold.js.map shipped by many different packages) have
    their sourceMappingURL comment removed from the generated JS instead, so
    browsers do not request missing .map URLs and ManifestStaticFilesStorage
    does not abort collectstatic with MissingFileError.
    """
    node_modules_path = os.path.join(cache_path, "node_modules")
    if not os.path.isdir(node_modules_path):
        return

    # Index available source maps in node_modules by basename. Packages ship
    # maps as .js.map, .mjs.map, .css.map, etc., so index all .map files.
    available_maps = {}
    for nm_root, _dirs, filenames in os.walk(node_modules_path):
        for filename in filenames:
            if filename.endswith(".map"):
                available_maps.setdefault(filename, []).append(
                    os.path.join(nm_root, filename),
                )

    for root, _dirs, filenames in os.walk(out_dir):
        for filename in filenames:
            if not filename.endswith(".js"):
                continue
            js_path = os.path.join(root, filename)
            with open(js_path, encoding="utf-8") as f:
                content = f.read()
            unresolved = []
            for match in SOURCE_MAP_RE.finditer(content):
                map_filename = match.group(1)
                if map_filename.startswith(("http://", "https://", "data:")):
                    continue
                if os.path.isabs(map_filename):
                    continue
                map_path = os.path.normpath(os.path.join(root, map_filename))
                if os.path.exists(map_path):
                    continue
                map_path_parent = os.path.dirname(map_path)
                map_base = os.path.basename(map_filename)
                # Copy next to the JS file itself so relative lookup works
                # even when the reference contained subdirectories.
                resolved = _resolve_map(map_base, available_maps) or _resolve_map(
                    map_filename,
                    available_maps,
                )
                if resolved is not None:
                    os.makedirs(map_path_parent, exist_ok=True)
                    shutil.copyfile(resolved, map_path)
                else:
                    unresolved.append(map_filename)
            if unresolved:
                unresolved_set = set(unresolved)

                def _replace_line(m, unresolved_set=unresolved_set):
                    line = m.group(0)
                    match = SOURCE_MAP_RE.search(line)
                    if match and match.group(1) in unresolved_set:
                        return ""
                    return line

                new_content = SOURCE_MAP_LINE_RE.sub(_replace_line, content)
                if new_content != content:
                    with open(js_path, "w", encoding="utf-8") as f:
                        f.write(new_content)
