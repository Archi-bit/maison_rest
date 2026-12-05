import os
import runpy
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase


class EnvironmentSettingsTest(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.backend_dir = Path(directory.name)
        config_dir = self.backend_dir / "config"
        config_dir.mkdir()
        self.settings_path = config_dir / "settings.py"
        shutil.copyfile(
            settings.BASE_DIR / "config" / "settings.py", self.settings_path
        )

    def write_env_file(self):
        (self.backend_dir / ".env").write_text(
            "SECRET_KEY=local-test-key\n"
            "DB_PASSWORD=local-test-password\n"
            "DB_HOST=127.0.0.1\n"
            "DB_PORT=55432\n"
            "DEBUG=True\n",
            encoding="utf-8",
        )

    def test_settings_load_backend_env_from_another_working_directory(self):
        self.write_env_file()

        with patch.dict(os.environ, {}, clear=True):
            loaded = runpy.run_path(str(self.settings_path))

        self.assertEqual(loaded["SECRET_KEY"], "local-test-key")
        self.assertTrue(loaded["DEBUG"])
        database = loaded["DATABASES"]["default"]
        self.assertEqual(database["PASSWORD"], "local-test-password")
        self.assertEqual(database["HOST"], "127.0.0.1")
        self.assertEqual(database["PORT"], "55432")

    def test_environment_variables_take_priority_over_env_file(self):
        self.write_env_file()
        environment = {
            "SECRET_KEY": "environment-test-key",
            "DB_PASSWORD": "environment-test-password",
            "DB_HOST": "db",
            "DB_PORT": "5432",
            "DEBUG": "False",
        }

        with patch.dict(os.environ, environment, clear=True):
            loaded = runpy.run_path(str(self.settings_path))

        self.assertEqual(loaded["SECRET_KEY"], environment["SECRET_KEY"])
        self.assertFalse(loaded["DEBUG"])
        database = loaded["DATABASES"]["default"]
        for key in ("PASSWORD", "HOST", "PORT"):
            self.assertEqual(database[key], environment[f"DB_{key}"])

    def test_settings_accept_environment_without_env_file(self):
        environment = {
            "SECRET_KEY": "environment-test-key",
            "DB_PASSWORD": "environment-test-password",
        }

        with patch.dict(os.environ, environment, clear=True):
            loaded = runpy.run_path(str(self.settings_path))

        self.assertEqual(loaded["SECRET_KEY"], environment["SECRET_KEY"])
        self.assertEqual(
            loaded["DATABASES"]["default"]["PASSWORD"], environment["DB_PASSWORD"]
        )
