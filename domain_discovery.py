"""发现并匿名验证 JM 网页镜像，不使用已登录的客户端。"""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from astrbot.api import logger
from curl_cffi import requests
from jmcomic import JmModuleConfig

# 发布页可能混有下载短链、路径和静态资源，只接受裸域名。
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
_ALBUM_LINK = re.compile(r"""href\s*=\s*["'][^"']*/album/\d+""", re.I)


def _session(proxy: str):
    return requests.Session(impersonate="chrome", timeout=6, proxy=proxy or None)


def _available(domain: str, proxy: str) -> bool:
    try:
        with _session(proxy) as session:
            response = session.get(f"https://{domain}/", max_redirects=3)
            final = urlsplit(response.url)
            return (
                response.status_code == 200
                and final.scheme == "https"
                and final.hostname == domain
                and bool(_ALBUM_LINK.search(response.text))
            )
    except Exception as exc:
        logger.debug(f"镜像 {domain} 检测失败 ({type(exc).__name__})")
        return False


def discover_domains(proxy: str) -> list[str]:
    """分别查询发布页和永久入口，按来源顺序保留通过检测的镜像。"""
    candidates = {}
    for source in (JmModuleConfig.get_html_domain_all, JmModuleConfig.get_html_domain):
        try:
            with _session(proxy) as session:
                found = source(postman=session)
            for value in [found] if isinstance(found, str) else found:
                host = value.strip().lower().rstrip("/")
                if len(host) <= 253 and _HOST.fullmatch(host):
                    candidates[host] = None
        except Exception as exc:
            logger.warning(f"JM 域名来源查询失败 ({type(exc).__name__})")

    with ThreadPoolExecutor(max_workers=4) as pool:
        checks = {host: pool.submit(_available, host, proxy) for host in candidates}
        return [host for host, check in checks.items() if check.result()]
