"""提供给 Agent 的网页搜索工具。

根据运行模式选择旧版摘要或 v2 结构化搜索；v2 返回可引用来源和证据附件。
同轮缓存避免重复请求，并保留搜索失败和来源限制供前端展示。
"""
import asyncio
import threading
from datetime import datetime, timezone
import httpx
from langchain_core.tools import tool

from ..config import get_web_capability_settings
from ..log_utils import agent_logger
from ..env_utils import get_env
from ..skills.skill_request_context import get_web_search_cache, is_web_fallback_blocked
from ..web.contracts import EvidenceBundle, SearchIntent, SearchRequest
from ..web.service import WebService


def get_web_service() -> WebService:
    """在非 legacy 模式需要时构造结构化网页服务。"""

    return WebService()


def _run_async(coroutine):
    """从同步工具运行异步请求；已有事件循环时在独立线程中运行。"""

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)

    result: dict[str, object] = {}

    def run_in_thread() -> None:
        try:
            result["value"] = asyncio.run(coroutine)
        except BaseException as exc:  # 将线程中的异常传回调用方。
            result["error"] = exc

    worker = threading.Thread(target=run_in_thread, daemon=True)
    worker.start()
    worker.join()
    if "error" in result:
        raise result["error"]
    return result["value"]


_LATEST_TERMS = ("最新", "当前", "今天", "近期发布", "latest", "most recent")


def infer_search_intent(query: str, requested_intent: SearchIntent = "general") -> SearchIntent:
    """仅当查询明确要求时效性时启用最新信息证据策略。"""

    if requested_intent != "general":
        return requested_intent
    normalized = query.lower()
    return "latest" if any(term in normalized for term in _LATEST_TERMS) else "general"


def render_search_for_agent(bundle: EvidenceBundle) -> str:
    """将结构化来源和限制转换为 Agent 可读文本。"""

    searched_at = bundle.searched_at.isoformat()
    if not bundle.sources:
        limitations = list(bundle.limitations)
        unavailable = {
            "search_provider_unavailable",
            "missing_api_key",
            "authentication_failed",
        }
        intro = "网页检索证据未获得可验证来源。"
        if any(code in unavailable for code in limitations):
            intro = "网页检索证据当前无法联网验证。"
        return (
            f"{intro}\n"
            f"Provider: {bundle.provider}\n"
            f"检索时间: {searched_at}\n"
            "限制: 无法确认该资源是否存在、是否官方、是否为最新版本。\n"
            f"限制代码: {', '.join(limitations)}"
        )

    lines = [
        "网页检索证据（仅以下来源可引用）",
        f"Provider: {bundle.provider}",
        f"检索时间: {searched_at}",
        "本轮证据边界：忽略会话中此前的网页摘要、模型记忆和未附 URL 的结论；只引用下面列出的来源字段。",
    ]
    if bundle.intent == "latest":
        lines.append("时间口径：发布日期表示内容发布时间；最近抓取表示检索系统抓取时间，两者不能互相替代。")
    for index, source in enumerate(bundle.sources, start=1):
        lines.extend(
            [
                f"[S{index}] {source.title}",
                f"URL: {source.url}",
                f"来源类型: {source.source_kind}",
                f"抓取状态: {source.fetch_status or 'not_fetched'}",
                f"官方域名匹配: {'yes' if source.official_domain_match else 'no'}",
            ]
        )
        if bundle.intent == "latest":
            if source.published_at:
                lines.append(f"发布日期: {source.published_at.date().isoformat()}")
            else:
                lines.append("发布日期：未提供，无法确认是否为最新")
            if source.last_crawled_at:
                lines.append(f"最近抓取: {source.last_crawled_at.date().isoformat()}")
        if source.snippet:
            lines.append(f"摘要: {source.snippet}")
    if bundle.limitations:
        lines.append(f"限制: {', '.join(bundle.limitations)}")
    return "\n".join(lines)


def _legacy_artifact(query: str) -> dict:
    return {
        "web_evidence": {
            "query": query,
            "searched_at": datetime.now(timezone.utc).isoformat(),
            "provider": "legacy_dashscope",
            "intent": infer_search_intent(query),
            "status": "unavailable",
            "sources": [],
            "limitations": ["legacy_unstructured_response"],
        }
    }


def _failure_artifact(query: str, intent: SearchIntent, code: str) -> dict:
    return {
        "web_evidence": {
            "query": query,
            "searched_at": datetime.now(timezone.utc).isoformat(),
            "provider": "structured_web",
            "intent": intent,
            "status": "unavailable",
            "sources": [],
            "limitations": [code, "cannot_confirm_existence"],
        }
    }


def _legacy_result_for_agent(result: str) -> str:
    """将旧版摘要标记为未验证线索，不能作为已核实证据。"""
    normalized = result.strip()
    if normalized.startswith(("错误:", "搜索失败", "搜索超时", "搜索异常")):
        return normalized
    return (
        "网页搜索返回以下 legacy 模型摘要（未验证，仅供线索，不能视为已核实事实）：\n"
        f"{normalized}\n\n"
        "限制：legacy provider 未返回可验证的来源 URL；如需可引用来源，请切换到支持结构化来源的搜索配置。"
    )


def _legacy_web_search(query: str) -> str:
    """保留旧版 DashScope 摘要调用，供 legacy 和 shadow 模式使用。"""

    api_key = get_env("DASHSCOPE_API_KEY", "")
    if not api_key:
        return "错误: 未配置 DASHSCOPE_API_KEY，无法执行网络搜索"

    try:
        response = httpx.post(
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": "qwen-plus",
                "messages": [
                    {
                        "role": "system",
                        "content": "你是一个搜索助手。请根据用户的查询，提供准确、有用的信息摘要。如果无法确定信息，请明确说明。回复使用中文。"
                    },
                    {
                        "role": "user",
                        "content": f"请搜索并总结以下信息：{query}"
                    }
                ],
                "enable_search": True,
                "temperature": 0.3,
                "max_tokens": 2000,
            },
            timeout=get_web_capability_settings().search_timeout_seconds,
        )

        if response.status_code == 200:
            result = response.json()
            content = result["choices"][0]["message"]["content"]
            agent_logger.info(f"Web search completed for: {query[:50]}")
            return content
        error = response.json().get("error", {}).get("message", str(response.status_code))
        return f"搜索失败: {error}"
    except httpx.TimeoutException:
        return "搜索超时，请稍后重试"
    except Exception as exc:
        agent_logger.error(f"Web search error: {exc}")
        return f"搜索异常: {str(exc)}"


@tool(response_format="content_and_artifact")
def web_search(
    query: str,
    intent: SearchIntent = "general",
    preferred_domains: list[str] | None = None,
) -> tuple[str, dict]:
    """搜索互联网获取实时信息。

    Args:
        query: 搜索查询内容，例如"摩托车火花塞市场价格趋势 2026"

    Returns:
        受限来源摘要文本及结构化证据 artifact.
    """
    if not query or not query.strip():
        return "Error: query must not be empty", _failure_artifact("", intent, "invalid_query")
    if is_web_fallback_blocked():
        return (
            "当前轮次指定的 SkillHub Skill 未成功执行，"
            "不得自动改用网页搜索。请向用户说明认证或执行失败；"
            "只有用户下一轮明确要求网页搜索时才可继续。",
            _failure_artifact(query, intent, "web_fallback_blocked"),
        )
    # 根据当前请求推断时效性，并复用本轮相同搜索的结果。
    effective_intent = infer_search_intent(query, intent)
    settings = get_web_capability_settings()
    cache = get_web_search_cache()
    cache_key = (
        f"{settings.mode}|legacy-single-attempt"
        if settings.mode in {"legacy", "shadow"}
        else f"{settings.mode}|{effective_intent}|{query.strip()}|{','.join(preferred_domains or [])}"
    )
    if cache is not None and cache_key in cache:
        content, artifact = cache[cache_key]
        return content, artifact
    if settings.mode == "legacy":
        result = (_legacy_result_for_agent(_legacy_web_search(query)), _legacy_artifact(query))
        if cache is not None:
            cache[cache_key] = result
        return result

    # shadow 模式试运行结构化路径，但用户仍收到旧版路径的结果。
    if settings.mode == "shadow":
        try:
            _run_async(get_web_service().build_evidence(SearchRequest(
                query=query,
                intent=effective_intent,
                preferred_domains=preferred_domains or [],
            )))
        except Exception as exc:
            agent_logger.warning(f"Web search shadow comparison failed: {exc}")
        result = (_legacy_result_for_agent(_legacy_web_search(query)), _legacy_artifact(query))
        if cache is not None:
            cache[cache_key] = result
        return result

    # v2 仅使用结构化路径；失败时返回明确限制，不静默回退到旧版。
    try:
        bundle = _run_async(get_web_service().build_evidence(SearchRequest(
            query=query,
            intent=effective_intent,
            preferred_domains=preferred_domains or [],
        )))
        artifact = {"web_evidence": bundle.model_dump(mode="json")}
        result = (render_search_for_agent(bundle), artifact)
        if cache is not None:
            cache[cache_key] = result
        return result
    except Exception as exc:
        agent_logger.error(f"Structured web search error: {exc}")
        result = (
            "网页检索证据当前无法联网验证，无法确认资源是否存在、是否官方或是否为最新版本。",
            _failure_artifact(query, effective_intent, "search_provider_unavailable"),
        )
        if cache is not None:
            cache[cache_key] = result
        return result
