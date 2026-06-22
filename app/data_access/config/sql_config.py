import os
from pathlib import Path

from dotenv import load_dotenv


class SQLConfig:
    """Base class for SQL database configuration.

    Loads environment variables from .env file at project root.
    Subclasses call _require(key) to retrieve mandatory variables.
    """

    def __init__(self):
        env_path = Path(__file__).resolve().parents[3] / ".env"
        load_dotenv(dotenv_path=env_path, override=False)

    def _require(self, key: str) -> str:
        """Return environment variable value or raise if missing.

        Args:
            key: Environment variable name.

        Returns:
            Variable value as string.

        Raises:
            EnvironmentError: If the variable is not set.
        """
        value = os.getenv(key)
        if value is None:
            raise EnvironmentError(f"Required environment variable '{key}' is not set.")
        return value
