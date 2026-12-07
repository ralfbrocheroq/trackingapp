import requests

DEFAULT_TIMEOUT = 10
DOWNLOAD_TIMEOUT = (10, 900)   # connect, read: building a big PDF can take several minutes


def normalize_server_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and not url.startswith(("http://", "https://")):
        url = "http://" + url
    return url


class ApiError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"[{status_code}] {detail}")


class ApiClient:
    """Thin wrapper around requests. Raises ApiError on any non-2xx response."""

    def __init__(self, server_url: str, token: str = None):
        self.server_url = normalize_server_url(server_url)
        self.token = token

    def _headers(self, extra: dict = None) -> dict:
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if extra:
            headers.update(extra)
        return headers

    @staticmethod
    def _detail(resp: requests.Response):
        try:
            return resp.json().get("detail", resp.text)
        except (ValueError, AttributeError):
            return resp.text

    def _handle(self, resp: requests.Response):
        if resp.status_code >= 400:
            raise ApiError(resp.status_code, self._detail(resp))
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    def get(self, path: str, params: dict = None):
        resp = requests.get(f"{self.server_url}{path}", headers=self._headers(), params=params, timeout=DEFAULT_TIMEOUT)
        return self._handle(resp)

    def get_bytes(self, path: str) -> bytes:
        """For authenticated file downloads that are small (screenshots)."""
        resp = requests.get(f"{self.server_url}{path}", headers=self._headers(), timeout=DEFAULT_TIMEOUT * 2)
        if resp.status_code >= 400:
            raise ApiError(resp.status_code, self._detail(resp))
        return resp.content

    def download(self, path: str, params: dict, dest_path: str) -> dict:
        """
        Streams a (possibly large) file to dest_path without holding it in memory.
        Returns the response headers (e.g. X-Export-Until, X-Export-Count).
        """
        with requests.get(
            f"{self.server_url}{path}",
            headers=self._headers(),
            params=params,
            stream=True,
            timeout=DOWNLOAD_TIMEOUT,
        ) as resp:
            if resp.status_code >= 400:
                raise ApiError(resp.status_code, self._detail(resp))
            with open(dest_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=256 * 1024):
                    if chunk:
                        f.write(chunk)
            return dict(resp.headers)

    def post(self, path: str, json_body: dict = None):
        resp = requests.post(f"{self.server_url}{path}", headers=self._headers(), json=json_body, timeout=DEFAULT_TIMEOUT)
        return self._handle(resp)

    def delete(self, path: str, params: dict = None):
        resp = requests.delete(
            f"{self.server_url}{path}",
            headers=self._headers(),
            params=params,
            timeout=DEFAULT_TIMEOUT * 6,   # deleting thousands of files can take a moment
        )
        return self._handle(resp)

    def post_multipart(self, path: str, data: dict, files: dict):
        """For screenshot uploads: data = form fields, files = {'image': (filename, bytes, mimetype)}."""
        resp = requests.post(
            f"{self.server_url}{path}",
            headers=self._headers(),
            data=data,
            files=files,
            timeout=DEFAULT_TIMEOUT * 2,
        )
        return self._handle(resp)


# ---- convenience functions used directly by the UI windows ----

def admin_login(server_url: str, email: str, password: str) -> dict:
    return ApiClient(server_url).post("/auth/admin/login", {"email": email, "password": password})


def admin_setup(server_url: str, name: str, email: str, password: str) -> dict:
    return ApiClient(server_url).post("/auth/setup", {"name": name, "email": email, "password": password})


def setup_status(server_url: str) -> dict:
    return ApiClient(server_url).get("/auth/setup-status")