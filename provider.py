import os
import tempfile
import traceback
import asyncio
import concurrent.futures
from typing import Callable, Optional, List, Tuple, Set
from threading import Lock

import jmcomic
from astrbot.api import logger
from jmcomic import JmMagicConstants

from .config import PluginConfig
from .models import ComicInfo, DownloadResult
from .storage import StorageManager


class JMProvider:
    """负责与 jmcomic 库交互，不包含任何 AstrBot 逻辑"""

    def __init__(self, config: PluginConfig, storage: StorageManager):
        self.config = config
        self.storage = storage
        self.client = None
        self._thread_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=1,  # 逐本排队，图片并发由 jmcomic 统一控制
            thread_name_prefix="jm_worker"
        )
        self.downloading_covers: Set[str] = set()
        self._download_lock = Lock()
        self._active_downloads = set()

        self.option = self._init_option(config)

    def _init_option(self, config: PluginConfig):
        pdf = {"pdf_dir": self.storage.dirs["pdfs"], "filename_rule": "Aid"}
        if config.pdf_password:
            pdf["encrypt"] = {"password": config.pdf_password}

        metadata = {}
        if config.proxy:
            metadata["proxies"] = {"http": config.proxy, "https": config.proxy}
        if cookies := config.cookies:
            metadata["cookies"] = cookies

        # 禁用 img2pdf 自身的日志，防止其输出明文 PDF 密码。
        return jmcomic.JmOption.construct({
            "client": {
                "impl": config.mode,
                "domain": config.domain_list if config.mode == "html" else [],
                "retry_times": 5,
                "postman": {"meta_data": metadata},
            },
            "dir_rule": {"base_dir": self.storage.dirs["downloads"]},
            "download": {
                "cache": True,
                "image": {"decode": True, "suffix": ".jpg"},
                "threading": {"image": config.max_threads, "photo": 1},
            },
            "plugins": {"after_album": [{"plugin": "img2pdf", "log": False, "kwargs": pdf}]},
        })

    def update_domains(self, domains: list[str], save: Callable[[list[str]], None]):
        """先准备新客户端，保存成功后切换，已在运行的下载继续使用旧选项。"""
        if self.config.mode == "html":
            # build_jm_client 会缓存下载客户端。复制选项保留登录态并清除旧缓存。
            option = self.option.copy_option()
            option.client["domain"] = list(domains)
            client = option.new_jm_client() if self.client is not None else None

        save(domains)
        self.config.domain_list = list(domains)
        if self.config.mode == "html":
            self.option, self.client = option, client

    @staticmethod
    def _create_client(option, config):
        if config.is_jm_login:
            if not config.jm_username or not config.jm_passwd:
                raise ValueError("缺少 JM 登录凭证")
            option.auth["username"] = config.jm_username
            option.auth["password"] = config.jm_passwd
            option.login_with_option_auth(force=True)
        return option.new_jm_client()

    def login(self) -> bool:
        try:
            self.client = self._create_client(self.option, self.config)
            return True
        except Exception as exc:
            logger.error(f"JM 客户端初始化失败，请检查登录配置及网络 ({type(exc).__name__})")
            return False

    def login_with_credentials(self, username: str, password: str) -> bool:
        """手动登录成功后再替换会话，失败时保留之前的登录状态。"""
        config = self.config.model_copy(update={
            "jm_username": username, "jm_passwd": password, "is_jm_login": True,
        })
        try:
            option = self._init_option(config)
            client = self._create_client(option, config)
        except Exception as exc:
            logger.warning(f"JM 登录失败 ({type(exc).__name__})")
            return False
        self.option, self.client = option, client
        self.config.jm_username = username
        self.config.jm_passwd = password
        self.config.is_jm_login = True
        return True

    def get_total_pages(self, album) -> int:
        """获取漫画总页数"""
        try:
            return sum(len(self.client.get_photo_detail(p.photo_id, False)) for p in album)
        except Exception as e:
            logger.error(f"获取总页数失败: {str(e)}")
            return 0

    def get_comic_detail(self, comic_id: str) -> Optional[ComicInfo]:
        """获取漫画详情并转换为标准 Model"""
        if not self.client and not self.login():
            return None

        try:
            album = self.client.get_album_detail(comic_id)

            return self._comic_info(album, self.get_total_pages(album))
        except Exception as e:
            logger.error(f"获取漫画详情失败 [{comic_id}]: {e}")
            return None

    @staticmethod
    def _comic_info(album, pages: int) -> ComicInfo:
        return ComicInfo(
            id=str(album.album_id), title=album.title, tags=album.tags or [],
            pub_date=getattr(album, "pub_date", ""), total_pages=pages,
        )

    def download_cover(self, album_id: str) -> Optional[str]:
        if not album_id.isascii() or not album_id.isdigit():
            return None
        with self._download_lock:
            if album_id in self.downloading_covers:
                return None
            self.downloading_covers.add(album_id)
        try:
            path = self.storage.get_cover_path(album_id)
            with tempfile.TemporaryDirectory(dir=self.storage.dirs["temp"]) as tmp:
                staging = os.path.join(tmp, "cover.jpg")
                self.client.download_album_cover(album_id, staging)
                if not os.path.getsize(staging):
                    return None
                os.replace(staging, path)
            return path
        except Exception as exc:
            logger.warning(f"封面下载失败 [{album_id}]: {exc}")
            return None
        finally:
            with self._download_lock:
                self.downloading_covers.discard(album_id)

    async def download_comic_async(self, comic_id: str) -> DownloadResult:
        """异步下载漫画入口"""
        with self._download_lock:
            if comic_id in self._active_downloads:
                return DownloadResult(success=False, message="该漫画正在下载中")
            self._active_downloads.add(comic_id)

        try:
            loop = asyncio.get_running_loop()
            # 在线程池中执行阻塞的下载任务
            return await loop.run_in_executor(
                self._thread_pool,
                self._download_sync,
                comic_id
            )
        except Exception as e:
            error_msg = f"下载异常: {str(e)}"
            logger.error(error_msg)
            if self.config.debug_mode:
                self.storage.save_debug_log(f"err_{comic_id}", traceback.format_exc())
            return DownloadResult(success=False, message=error_msg)
        finally:
            with self._download_lock:
                self._active_downloads.discard(comic_id)

    def _download_sync(self, comic_id: str):
        """同步下载逻辑 (运行在线程池中)"""
        if not self.client and not self.login():
            raise RuntimeError("JM 客户端初始化失败")
        result = jmcomic.download_album(comic_id, self.option)
        path = self.storage.get_pdf_path(comic_id)
        exports = result.manifest.get_export_filepath_list("pdf")
        if not any(os.path.abspath(f) == os.path.abspath(path) for f in exports) or not os.path.getsize(path):
            return DownloadResult(success=False, message="本次下载未生成有效的 PDF 文件")
        info = self._comic_info(result.detail, len(result.manifest.image_filepath_list))
        return DownloadResult(success=True, message="下载完成", file_path=path, info=info)

    def search_site(self, query: str, page: int = 1) -> List[Tuple[str, str]]:
        """搜索"""
        if not self.client and not self.login():
            return []
        try:
            # 返回 [(id, title), ...]
            resp = self.client.search_site(query, page=page)
            return list(resp.iter_id_title())
        except Exception as e:
            logger.error(f"搜索失败: {e}")
            return []

    def close(self):
        self._thread_pool.shutdown(wait=False)

    def search_author_works(self, author_name: str, limit: int = 5) -> Tuple[int, List[Tuple[str, str]]]:
        """搜索作者作品，支持自动翻页直到满足 limit 数量"""
        if not self.client and not self.login():
            return 0, []

        all_results = []
        total_count = 0
        current_page = 1

        try:
            logger.info(f"正在搜索作者: {author_name}, 目标数量: {limit}")
            while len(all_results) < limit:
                # 使用 ORDER_BY_LATEST 确保按最新排序
                resp = self.client.search_site(
                    search_query=author_name,
                    page=current_page,
                    order_by=JmMagicConstants.ORDER_BY_LATEST
                )

                if current_page == 1:
                    total_count = resp.total
                    if total_count == 0:
                        break

                page_results = list(resp.iter_id_title())
                if not page_results:
                    break

                all_results.extend(page_results)

                # 如果已经获取了所有存在的作品，停止翻页
                if len(all_results) >= total_count:
                    break

                current_page += 1

            return total_count, all_results[:limit]
        except Exception as e:
            logger.error(f"搜索作者失败: {e}")
            return 0, []
