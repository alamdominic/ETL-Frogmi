class FrogmiAPIError(Exception):
    """Raised when Frogmi API returns a non-200 HTTP response.

    Attributes:
        status_code: HTTP status code returned by the API.
        url:         URL that triggered the error.
        body:        Raw response text (may contain API error detail).
        cause:       Original requests.HTTPError.
    """

    def __init__(self, status_code: int, url: str, body: str, cause: Exception):
        self.status_code = status_code
        self.url = url
        self.body = body
        self.cause = cause
        super().__init__(
            f"Frogmi API error {status_code} | url={url} | body={body!r}"
        )
