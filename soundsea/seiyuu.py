"""声优图谱 API v1 客户端与错误降级（design-v1 §1/§2）。

错误分类：401→auth（检查口令），404→notfound（接口停用或角色不存在），
502→upstream（保留数据可重试），503→wait（图片等待，遵循 Retry-After）。
"""
from __future__ import annotations

import httpx


class SeiyuuError(Exception):
    def __init__(self, kind: str, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.kind = kind            # auth / notfound / upstream / wait / offline / disabled
        self.retry_after = retry_after


class SeiyuuClient:
    def __init__(self, base_url: str, token: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        if not self.token:
            raise SeiyuuError("disabled", "对接未启用：未配置 SEIYUU_TOKEN")
        try:
            resp = httpx.request(
                method, self.base_url + path, headers=self._headers(),
                timeout=10.0, **kwargs,
            )
        except httpx.HTTPError as exc:
            raise SeiyuuError("offline", f"图谱不可达: {exc}") from exc
        if resp.status_code == 401:
            raise SeiyuuError("auth", "认证失败（401）：请检查对接口令")
        if resp.status_code == 404:
            raise SeiyuuError("notfound", "资源不存在（404）：接口停用或角色不存在")
        if resp.status_code == 502:
            raise SeiyuuError("upstream", "上游暂时失败（502）：已有数据保留，可重试")
        if resp.status_code == 503:
            retry = resp.headers.get("Retry-After")
            raise SeiyuuError(
                "wait", "图片等待（503）", int(retry) if retry and retry.isdigit() else None
            )
        resp.raise_for_status()
        return resp

    def health(self) -> dict:
        return self._request("GET", "/health").json()

    def list_characters(self, q: str = "", star: int | None = None,
                        offset: int = 0, limit: int = 20) -> dict:
        params: dict = {"offset": offset, "limit": limit}
        if q:
            params["q"] = q
        if star is not None:
            params["star"] = star
        return self._request("GET", "/characters", params=params).json()

    def get_character(self, character_id: str) -> dict:
        return self._request("GET", f"/characters/{character_id}").json()

    def online_search(self, q: str, offset: int = 0, limit: int = 20) -> dict:
        return self._request(
            "GET", "/online/characters", params={"q": q, "offset": offset, "limit": limit}
        ).json()

    def import_character(self, character_id: str) -> dict:
        return self._request("POST", f"/characters/{character_id}/import").json()

    def get_image(self, character_id: str) -> bytes:
        return self._request("GET", f"/characters/{character_id}/image").content
