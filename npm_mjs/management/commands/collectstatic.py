import os

from django.contrib.staticfiles.management.commands.collectstatic import (
    Command as CollectStaticCommand,
)

from npm_mjs.source_maps import copy_missing_source_maps
from npm_mjs.paths import PROJECT_PATH, TRANSPILE_CACHE_PATH


class Command(CollectStaticCommand):
    def set_options(self, *args, **options):
        return_value = super().set_options(*args, **options)
        self.ignore_patterns += [
            "js/*.mjs",
            "js/*.ts",
            "js/*.tsx",
            "js/modules/*",
            "js/plugins/*",
            "js/workers/*",
        ]
        return return_value

    def handle(self, *args, **options):
        # Third-party bundles may reference .map files that rspack does not
        # emit. Ensure they exist even when transpile skipped (cached build).
        out_dir = os.path.join(PROJECT_PATH, "static-transpile", "js")
        if os.path.isdir(out_dir):
            copy_missing_source_maps(out_dir, TRANSPILE_CACHE_PATH)
        return super().handle(*args, **options)
