from pathlib import Path

from app.core.config import PROJECT_ROOT, Settings


def test_settings_env_file_is_independent_of_working_directory():
    env_file = Path(Settings.model_config["env_file"])

    assert env_file.is_absolute()
    assert env_file == PROJECT_ROOT / ".env"
