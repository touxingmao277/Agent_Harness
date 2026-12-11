"""MCP 网关访问 ERP 后端的 HTTP 客户端。

共享异步连接池并统一超时、并发上限和错误响应格式；工具层只需提供路径和参数。
客户端关闭后再次访问会重建连接池，以支持服务生命周期内的恢复。
"""
import httpx
import json
from typing import Optional
from .server_config import ERP_BASE_URL, HTTP_TIMEOUT, HTTP_MAX_CONNECTIONS


class ERPHttpClient:
    """共享 ERP 连接池，按需创建底层异步客户端。"""
    _instance: Optional['ERPHttpClient'] = None
    _client: Optional[httpx.AsyncClient] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=ERP_BASE_URL,
                timeout=httpx.Timeout(HTTP_TIMEOUT),
                limits=httpx.Limits(
                    max_connections=HTTP_MAX_CONNECTIONS,
                    max_keepalive_connections=10,
                ),
                headers={"Content-Type": "application/json"},
            )
        return self._client

    async def get(self, path: str, params: Optional[dict] = None) -> dict:
        """GET 请求"""
        # 过滤掉 None 值的参数
        if params:
            params = {k: v for k, v in params.items() if v is not None}
        response = await self.client.get(path, params=params)
        return self._handle_response(response)

    async def post(self, path: str, json_data: Optional[dict] = None, params: Optional[dict] = None) -> dict:
        """POST 请求"""
        if params:
            params = {k: v for k, v in params.items() if v is not None}
        response = await self.client.post(path, json=json_data, params=params)
        return self._handle_response(response)

    async def put(self, path: str, json_data: Optional[dict] = None, params: Optional[dict] = None) -> dict:
        """PUT 请求"""
        if params:
            params = {k: v for k, v in params.items() if v is not None}
        response = await self.client.put(path, json=json_data, params=params)
        return self._handle_response(response)

    async def patch(self, path: str, params: Optional[dict] = None) -> dict:
        """PATCH 请求"""
        if params:
            params = {k: v for k, v in params.items() if v is not None}
        response = await self.client.patch(path, params=params)
        return self._handle_response(response)

    async def delete(self, path: str) -> dict:
        """DELETE 请求"""
        response = await self.client.delete(path)
        return self._handle_response(response)

    def _handle_response(self, response: httpx.Response) -> dict:
        """保留成功响应；将 HTTP 错误或非 JSON 响应转换为统一结构。"""
        try:
            data = response.json()
            if 200 <= response.status_code < 300:
                return data

            if isinstance(data, dict) and isinstance(data.get("message"), str):
                return {
                    "code": response.status_code,
                    "message": data["message"],
                    "data": None,
                }
            return {
                "code": response.status_code,
                "message": f"HTTP Error: {response.status_code}",
                "data": None,
            }
        except json.JSONDecodeError:
            return {
                "code": response.status_code,
                "message": f"HTTP Error: {response.status_code}",
                "data": None,
            }

    async def close(self):
        """关闭客户端"""
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# 全局单例
erp_client = ERPHttpClient()
