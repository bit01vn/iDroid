# SPDX-License-Identifier: GPL-3.0-or-later
"""Install a complete viewer with atomic per-file replacements."""
import argparse
import os
from pathlib import Path
import shutil
import tempfile


class PanelRuntime:
    def install(self, source: Path, destination: Path):
        if destination.is_file() and source.read_bytes() == destination.read_bytes():
            return
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=destination.name + '.', dir=destination.parent)
        try:
            with os.fdopen(descriptor, 'wb') as output, source.open('rb') as original:
                shutil.copyfileobj(original, output)
            shutil.copymode(source, temporary)
            os.replace(temporary, destination)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def stage(self, repository: Path, runtime: Path):
        target = runtime / 'bin'
        entrypoint = target / 'web-panel.py'
        self.install(repository / 'docker/web-panel.py', entrypoint)
        self.install(repository / 'docker/host-network.py', target / 'host-network.py')
        package = repository / 'docker/idroid_web_panel'
        for source in sorted(package.iterdir()):
            if source.suffix in ('.py', '.html', '.js') and source.is_file():
                self.install(source, target / package.name / source.name)
        source_native = repository / 'build/panel-native/libidroid-panel-encoder.so'
        native = target / source_native.name
        if source_native.is_file():
            self.install(source_native, native)
            return entrypoint, native
        # Unlink preserves existing mappings while future viewers use Pillow.
        native.unlink(missing_ok=True)
        return entrypoint, None


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('repository', type=Path)
    parser.add_argument('runtime', type=Path)
    arguments = parser.parse_args()
    PanelRuntime().stage(arguments.repository, arguments.runtime)
