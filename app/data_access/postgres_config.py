"""PostgreSQL database configuration module.

Provides PostgreSQL-specific configuration by reading environment variables
with POSTGRES_ prefix.

Required environment variables:
    - POSTGRES_HOST: PostgreSQL server hostname or IP
    - POSTGRES_PORT: PostgreSQL server port (typically 5432)
    - POSTGRES_USER: PostgreSQL username
    - POSTGRES_PASSWORD: PostgreSQL password
    - POSTGRES_DATABASE: PostgreSQL database name

Consumed by:
    - config.data_base_engine_factory.DatabaseEngineFactory

Consumes:
    - config.sql_config.SQLConfig (base class)
"""

from .config.sql_config import SQLConfig


class PostgreSQLConfig(SQLConfig):
    """PostgreSQL database configuration.

    Retrieves PostgreSQL connection parameters from environment variables.
    Inherits environment loading behavior from SQLConfig.

    Used by:
        DatabaseEngineFactory._build_url_connection_PostgreSQL()

    Example:
        >>> config = PostgreSQLConfig()
        >>> host = config.get_host()
    """

    def __init__(self):
        """Initialize PostgreSQL configuration and load environment variables."""
        super().__init__()

    def get_host(self) -> str:
        """Get PostgreSQL host from POSTGRES_HOST environment variable.

        Returns:
            PostgreSQL server hostname or IP address.
        """
        return self._require("POSTGRES_HOST")

    def get_port(self) -> str:
        """Get PostgreSQL port from POSTGRES_PORT environment variable.

        Returns:
            PostgreSQL server port number.
        """
        return self._require("POSTGRES_PORT")

    def get_user(self) -> str:
        """Get PostgreSQL username from POSTGRES_USER environment variable.

        Returns:
            PostgreSQL authentication username.
        """
        return self._require("POSTGRES_USER")

    def get_password(self) -> str:
        """Get PostgreSQL password from POSTGRES_PASSWORD environment variable.

        Returns:
            PostgreSQL authentication password.
        """
        return self._require("POSTGRES_PASSWORD")

    def get_database(self) -> str:
        """Get PostgreSQL database name from POSTGRES_DATABASE environment variable.

        Returns:
            PostgreSQL database name to connect to.
        """
        return self._require("POSTGRES_DATABASE")
