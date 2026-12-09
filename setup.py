"""Build the wheel's trusted v4 defaults from their canonical repository files."""
from pathlib import Path
import shutil

from setuptools import setup
from setuptools.command.build_py import build_py as _build_py


class build_py(_build_py):
    def run(self):
        super().run()
        root = Path(__file__).parent
        target = Path(self.build_lib) / "hive" / "_data"
        files = (
            "slots.yaml",
            "pantheon-capabilities.yaml",
            "pantheon-verifiers.yaml",  # optional catalog authored by a separate worker
            "pantheon-model-catalog.json",  # optional catalog authored by a separate worker
            "agent_context_policy.yaml",
            "capability_types.json",  # existing CLI parser's eagerly-loaded option schema
        )
        for name in files:
            source = root / "configs" / name
            if source.is_file():
                dest = target / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, dest)
        # builtin_identity hashes this script even for site-only work orders.
        speech_script = root / "src" / "hive" / "windows_speech.ps1"
        if speech_script.is_file():
            shutil.copy2(speech_script, Path(self.build_lib) / "hive" / speech_script.name)
        for name in ("theme-packs", "pantheon-example", "pantheon-operator-example", "pantheon-trial-example", "pantheon-fixtures"):
            source = root / "configs" / name
            if source.is_dir():
                dest = target / name
                if dest.exists():
                    shutil.rmtree(dest)
                shutil.copytree(source, dest)


setup(
    cmdclass={"build_py": build_py},
    package_data={"hive": ["*.ps1", "_data/**/*", "_data/*"]},
)
