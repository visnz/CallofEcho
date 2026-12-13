"""Server-side SeiyuuGraph integration v1 client."""
from urllib.parse import quote
import httpx


class SeiyuuError(Exception):
    def __init__(self, kind, message, retry_after=None, status=502):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after
        self.status = status


class SeiyuuClient:
    def __init__(self, base_url: str, token: str, timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _request(self, method, path, **kwargs):
        if not self.token:
            raise SeiyuuError("disabled", "图谱对接未启用", status=503)
        try:
            response = httpx.request(method, self.base_url + path, timeout=self.timeout,
                                     headers={"Authorization": f"Bearer {self.token}"},
                                     follow_redirects=False, trust_env=False, **kwargs)
        except httpx.HTTPError as exc:
            raise SeiyuuError("offline", "图谱暂时不可达") from exc
        status = response.status_code
        if status == 401:
            raise SeiyuuError("auth", "图谱认证失败，请检查服务端口令", status=401)
        if status == 404:
            message = "图谱接口未启用" if path in ("/health", "/characters") else "角色或图片不可用"
            raise SeiyuuError("notfound", message, status=404)
        if status == 503 and path.endswith("/image"):
            retry = response.headers.get("Retry-After", "")
            raise SeiyuuError("wait", "图谱图片等待中", int(retry) if retry.isdecimal() else None, 503)
        if not response.is_success:
            raise SeiyuuError("upstream", "图谱暂时无法返回资料")
        return response

    def _json(self, method, path, **kwargs):
        response = self._request(method, path, **kwargs)
        try:
            data = response.json()
        except ValueError as exc:
            raise SeiyuuError("upstream", "图谱返回了不可读的响应") from exc
        if not isinstance(data, dict):
            raise SeiyuuError("upstream", "图谱返回了不可读的响应")
        return data

    def health(self):
        return self._json("GET", "/health")

    def list_characters(self, q="", star=None, offset=0, limit=20):
        params = {"offset": offset, "limit": limit, "q": q}
        if star is not None:
            params["min_stars"] = star
        return self._json("GET", "/characters", params=params)

    def get_character(self, character_id):
        return self._json("GET", f"/characters/{quote(character_id, safe='')}")

    def online_search(self, q, offset=0, limit=20):
        return self._json("GET", "/online/characters", params={"q": q, "offset": offset, "limit": limit})

    def import_character(self, character_id):
        return self._json("POST", f"/characters/{quote(character_id, safe='')}/import", json={})

    def get_image(self, character_id):
        return self._request("GET", f"/characters/{quote(character_id, safe='')}/image").content
