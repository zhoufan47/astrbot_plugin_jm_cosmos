import asyncio
import os
import subprocess
import sys

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.core.message.message_event_result import MessageEventResult
from astrbot.api.star import Context, Star, register
from astrbot.api.message_components import Plain, Image, File, At
from astrbot.api import AstrBotConfig, logger

from .thirdpartyapi import discordPoster
from .config import PluginConfig
from .domain_discovery import discover_domains
from .utils import validate_comic_id
from .service import JMCosmosService


@register(
    "jm_cosmos",
    "zhoufan47",
    "JM 漫画搜索与下载，支持 PDF 加密、ZIP 打包、自动检测镜像域名、下载统计和画风评估。",
    "1.13.0",
    "https://github.com/zhoufan47/astrbot_plugin_jm_cosmos",
)
class JMCosmosPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)

        # 1. 加载配置
        self.service = None
        self.plugin_config = config
        self.cfg = PluginConfig.from_dict(config)
        self._domain_lock = asyncio.Lock()

        # 2. 初始化业务服务
        self.db_path = os.path.join(
            self.context.get_config().get("data_dir", "data"),
            "db", "jm_cosmos.db"
        )

    async def initialize(self):
        self.service = await asyncio.to_thread(JMCosmosService, self.cfg, "jm_cosmos", self.db_path)
        if self.cfg.is_discord_post and not self.cfg.discord_poster_api_url:
            logger.warning("Discord 转发已开启，但未填写 discord_poster_api_url，已跳过转发")

    async def terminate(self):
        if self.service:
            await self.service.shutdown()

    def _llm_provider(self, event, *, art_style=False):
        ids = [self.cfg.llm_provider_id]
        if art_style:
            ids.insert(0, self.cfg.art_style_llm_provider_id)
        for provider_id in ids:
            if provider_id:
                provider = self.context.get_provider_by_id(provider_id)
                if provider:
                    return provider
                logger.warning(f"未找到 LLM 提供商 [{provider_id}]，尝试回退")
        return self.context.get_using_provider(event.unified_msg_origin)

    async def _send_download(self, event: AstrMessageEvent, pdf_path: str):
        path = pdf_path
        try:
            if self.cfg.output_mode == "PDF+ZIP":
                path = await asyncio.to_thread(self.service.storage.zip_pdf, pdf_path)
            file_size_mb = await asyncio.to_thread(os.path.getsize, path) / (1024 * 1024)
        except Exception as exc:
            logger.exception(f"准备下载文件失败 [{pdf_path}]: {exc}")
            yield event.plain_result(f"❌ 无法生成 {self.cfg.output_mode} 下载文件，请联系管理员检查日志。")
            return

        if file_size_mb > 90 and not self.cfg.survival_mode:
            yield event.plain_result(f"⚠️ 文件较大 ({file_size_mb:.2f}MB)，可能发送失败。")
        yield event.chain_result([File(name=os.path.basename(path), file=path)])

    @filter.command("jm")
    async def cmd_download(self, event: AstrMessageEvent, comic_id: str):
        """下载漫画: /jm [ID]"""
        async for result in self._download(event, comic_id, interactive=True):
            yield result

    @filter.llm_tool(name="download_comic")
    async def tool_download(self, event: AstrMessageEvent, comic_id: str) -> MessageEventResult:
        '''下载本子（漫画）

        Args:
            comic_id(string): 本子ID、漫画ID
        '''
        async for result in self._download(event, comic_id, interactive=False):
            yield result

    async def _download(self, event, comic_id: str, *, interactive: bool):
        if not validate_comic_id(comic_id):
            yield event.plain_result("❌ 请提供有效的数字漫画 ID")
            return
        if not self.cfg.survival_mode:
            yield event.plain_result(f"⏳ 开始请求下载 [{comic_id}]...")
            summary = await asyncio.to_thread(self.service.download_summary, comic_id)
            yield event.plain_result(summary or f"漫画[{comic_id}]是第一次下载,你发现了新大陆！")

        download = await self.service.download_comic(
            comic_id, event.get_sender_id(), event.get_sender_name()
        )
        if not download.success:
            yield event.plain_result(f"❌ {download.message}")
            return

        info = download.info
        if not self.cfg.survival_mode:
            yield event.plain_result(f"✅ {download.message}")
            if interactive and "yaoi" in info.tags:
                yield event.plain_result(f"‼警告‼：检测到[{comic_id}]含有[yaoi]标签！这是黑车！")
        async for result in self._send_download(event, download.file_path):
            yield result

        if self.cfg.survival_mode:
            return
        evaluate = interactive and self.cfg.evaluation_enabled
        cover = None
        if self.cfg.discord_enabled or evaluate:
            cover = await self.service.get_cover(info.id)
        if self.cfg.discord_enabled:
            await discordPoster.post_to_discord(
                comic_id, f"{info.id}-{info.title}", info.to_display_string(),
                info.tags, cover or "", download.file_path, api_url=self.cfg.discord_poster_api_url,
            )
        if not interactive:
            return
        if evaluate:
            async for result in self._evaluate(event, comic_id, cover):
                yield result
        async for result in self._recommend(event, info):
            yield result

    async def _evaluate(self, event, comic_id, cover):
        if not cover:
            yield event.plain_result(f"⚠️ 漫画 [{comic_id}] 无封面图片，跳过画风评估")
            return
        try:
            provider = self._llm_provider(event, art_style=True)
            if not provider:
                yield event.plain_result("⚠️ 未找到可用的 LLM 提供商，跳过画风评估")
                return
            yield event.plain_result(f"🎨 正在对 [{comic_id}] 进行画风评估，请稍候...")
            success, evaluation = await self.service.evaluate_art_style(comic_id, cover, provider)
            if success:
                yield event.plain_result(f"🎨 [{comic_id}] 画风评估报告：\n{evaluation}")
            else:
                yield event.plain_result(f"⚠️ [{comic_id}] 画风评估失败：{evaluation}")
        except Exception as exc:
            logger.exception("画风评估失败")
            yield event.plain_result(f"⚠️ 画风评估过程发生异常: {exc}")

    async def _recommend(self, event, info):
        # 标签推荐：过滤无效标签后，查询数据库中常下载该类漫画的用户并@TA
        try:
            if info.tags:
                invalid_tags = {'中文', '汉化', '翻译', '字幕', '原版', '完整版', '单行本'}
                valid_tags = [t for t in info.tags if t and t.strip() not in invalid_tags]
                components = []
                for tag in valid_tags:
                    rec = await asyncio.to_thread(
                        self.service.db.get_top_download_user_by_tag, tag, 20
                    )
                    if not rec:
                        continue
                    rec_user_id, rec_count = rec
                    rec_user = await asyncio.to_thread(self.service.db.get_user_by_id, rec_user_id)
                    if rec_user:
                        components.append(Plain(f"TAG:{tag} 推荐用户："))
                        components.append(At(qq=rec_user.UserId))
                        components.append(Plain(f"(该类下载{rec_count}次)\n"))
                if components:
                    yield event.chain_result(components)
        except Exception as e:
            logger.error(f"标签推荐过程发生异常: {e}")

    @filter.command("xp大调查")
    async def cmd_investigate(self, event: AstrMessageEvent):
        """调查指定用户的性癖: /jm大调查 @用户"""
        if self.cfg.survival_mode:
            return
        # 从消息中提取@的用户ID
        target_user_id = None
        for comp in event.message_obj.message:
            if isinstance(comp, At) and comp.qq != 'all':
                target_user_id = str(comp.qq)
                break

        if not target_user_id:
            yield event.plain_result("❌ 请@一个用户，例如: /jm大调查 @小明")
            return

        yield event.plain_result(f"🔍 正在调查用户 [{target_user_id}] 的性癖，请稍候...")

        # 获取LLM provider：优先使用配置指定的，否则使用当前默认模型
        llm_provider = self._llm_provider(event)

        if not llm_provider:
            yield event.plain_result("❌ 未配置用于文本生成任务的 LLM 提供商。")
            return

        report_image_path, report_text = await self.service.investigate_user(
            target_user_id, llm_provider=llm_provider
        )

        if not report_image_path:
            yield event.plain_result(report_text)
            return

        # 先发送文字报告
        yield event.plain_result(report_text)

        # 再发送报告图片（如果生成成功）
        yield event.image_result(report_image_path)

    @filter.command("jminfo")
    async def cmd_info(self, event: AstrMessageEvent, comic_id: str):
        """查看详情: /jminfo [ID]"""
        if self.cfg.survival_mode:
            return
        async for result in self._show_info(event, comic_id):
            yield result

    async def _show_info(self, event, comic_id):
        info, cover_path = await self.service.get_comic_info(comic_id)

        if not info:
            yield event.plain_result(f"❌ 无法获取漫画 [{comic_id}] 的信息")
            return

        yield event.plain_result(info.to_display_string())
        summary = await asyncio.to_thread(self.service.download_summary, comic_id)
        if summary:
            yield event.plain_result(summary)
        if cover_path:
            yield event.chain_result([Image.fromFileSystem(cover_path)])

    def _password_message(self):
        if not self.cfg.pdf_password:
            return "当前 PDF 未加密"
        return f"当前密码【{self.cfg.pdf_password}】"

    @filter.command("jmpassword")
    async def jmpassword(self, event: AstrMessageEvent):
        if self.cfg.survival_mode:
            return
        yield event.plain_result(self._password_message())

    @filter.llm_tool("jmpassword")
    async def tool_password(self, event: AstrMessageEvent) -> MessageEventResult:
        '''查询当前本子的密码

        '''
        if self.cfg.survival_mode:
            return
        yield event.plain_result(self._password_message())

    @filter.command("jmsearch")
    async def cmd_search(self, event: AstrMessageEvent):
        """搜索: /jmsearch [关键词]"""
        if self.cfg.survival_mode:
            return
        args = event.message_str.strip().split()
        if len(args) < 2:
            return

        query = args[1]
        results = await asyncio.to_thread(self.service.provider.search_site, query)
        if not results:
            yield event.plain_result("未找到相关结果。")
            return

        if len(args) > 2:
            if not validate_comic_id(args[2]) or not 1 <= int(args[2]) <= len(results):
                yield event.plain_result(f"❌ 请输入 1 到 {len(results)} 之间的序号")
                return
            cid, _ = results[int(args[2]) - 1]
            async for result in self._show_info(event, cid):
                yield result
            return

        items = results[:10]
        if not self.cfg.show_cover:
            lines = [f"• {cid}: {title}" for cid, title in items]
            yield event.plain_result("🔍 搜索结果 (前10条):\n" + "\n".join(lines))
            return

        components = [Plain("🔍 搜索结果 (前10条):")]
        for cid, title in items:
            components.append(Plain(f"\n• {cid}: {title}"))
            cover = await self.service.get_cover(str(cid))
            if cover:
                components.append(Image.fromFileSystem(cover))
        yield event.chain_result(components)

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("jmdomain")
    async def cmd_domain(self, event: AstrMessageEvent, action: str = "update"):
        """自动检测可用 JM 网页镜像并保存到插件配置。"""
        if action.lower() != "update":
            yield event.plain_result("❌ 用法：/jmdomain 或 /jmdomain update")
            return
        if self._domain_lock.locked():
            yield event.plain_result("❌ 正在检测 JM 域名，请勿重复执行。")
            return

        async with self._domain_lock:
            if not self.cfg.survival_mode:
                yield event.plain_result("⏳ 正在获取并验证 JM 网页镜像…")
            try:
                domains = await asyncio.wait_for(
                    asyncio.to_thread(discover_domains, self.cfg.proxy), timeout=45
                )
                if not domains:
                    yield event.plain_result("❌ 未检测到可用的 JM 网页镜像，已保留原配置。")
                    return
                self.service.provider.update_domains(domains, self._save_domains)
            except asyncio.TimeoutError:
                yield event.plain_result("❌ JM 域名检测超时，已保留原配置。")
                return
            except Exception:
                logger.exception("JM 域名检测或保存失败")
                yield event.plain_result("❌ JM 域名更新失败，请检查网络和插件配置文件写入权限。")
                return

        if not self.cfg.survival_mode:
            status = "网页端已生效" if self.cfg.mode == "html" else "当前为 API 模式，切换到网页端后生效"
            yield event.plain_result(
                f"✅ 已保存 {len(domains)} 个可用 JM 镜像，{status}。\n" + "\n".join(domains)
            )

    def _save_domains(self, domains: list[str]):
        config = self.plugin_config
        old = config.get("domain_list")
        config["domain_list"] = domains
        try:
            config.save_config()
        except Exception:
            if old is None:
                config.pop("domain_list", None)
            else:
                config["domain_list"] = old
            raise

    @filter.command("jmlogin")
    async def cmd_login(self, event: AstrMessageEvent):
        """登录JM帐号: /jmlogin [用户名] [密码] (不带参数则使用配置)"""
        args = event.message_str.strip().split()

        # 默认使用配置中的账号密码
        username = self.cfg.jm_username
        password = self.cfg.jm_passwd

        # 如果指令提供了参数，则更新
        if len(args) >= 3:
            username = args[1]
            password = args[2]
        if not username or not password:
            yield event.plain_result("❌ 未提供账号密码，且配置文件中未设置。\n用法: /jmlogin [用户名] [密码]")
            return

        if not self.cfg.survival_mode:
            yield event.plain_result("⏳ 正在尝试登录...")
        if not await asyncio.to_thread(self.service.provider.login_with_credentials, username, password):
            yield event.plain_result("❌ 登录失败，请检查账号密码或网络连通性。")
        elif not self.cfg.survival_mode:
            yield event.plain_result("✅ 登录成功！Cookies 已更新。")

    @filter.command("jmstat")
    async def statistics(self, event: AstrMessageEvent):
        """查询统计信息

        用法:
        /jmstat 最多下载用户
        /jmstat 最多下载漫画
        /jmstat 妹控
        /jmstat NTR之王
        /jmstat 最爱开大车
        /jmstat 骨科
        /jmstat 炼铜
        """

        if self.cfg.survival_mode:
            return
        args = event.message_str.strip().split()
        if len(args) < 2:
            yield event.plain_result(
                "用法:\n/jmstat 最多下载用户\n "
                "/jmstat 最多下载漫画\n"
                "/jmstat 妹控\n"
                "/jmstat NTR之王\n"
                "/jmstat 最爱开大车\n"
                "/jmstat 骨科\n"
                "/jmstat 炼铜\n"
                "/jmstat 自定义 [自定义TAG]"
            )
            return
        action = args[1]
        db = self.service.db
        if action == "最多下载漫画":
            comic_id = await asyncio.to_thread(db.query_most_download_comic)
            yield event.plain_result(f"下载最多的漫画是 [{comic_id}]")
            return
        if action == "最多下载用户":
            user_id = await asyncio.to_thread(db.query_most_download_user)
            label = "下载最多的用户"
        else:
            tags = {"妹控": "兄妹", "ntr之王": "NTR", "最爱开大车": "年上", "骨科": "乱伦", "炼铜": "萝莉"}
            tag = tags.get(action.lower())
            if action == "自定义" and len(args) >= 3:
                tag = action = args[2]
            if not tag:
                yield event.plain_result("❌ 请输入有效的统计类型或使用 /jmstat 自定义 [TAG]")
                return
            user_id = await asyncio.to_thread(db.get_most_download_user_id_by_tag, tag)
            label = f"【{action}】指数最高的用户"
        user = await asyncio.to_thread(db.get_user_by_id, user_id) if user_id else None
        if user:
            yield event.plain_result(f"噔噔噔！⭐️截止今天，{label}是{user.UserName}[{user.UserId}]")
        else:
            yield event.plain_result(f"暂时没有找到{label}")

    @filter.command("jmauthor")
    async def cmd_author(self, event: AstrMessageEvent):
        """搜索作者作品: /jmauthor [作者名] [数量]"""
        if self.cfg.survival_mode:
            return
        parts = event.message_str.strip().split()
        if len(parts) < 3:
            yield event.plain_result("用法: /jmauthor [作者名] [数量]\n例如: /jmauthor 水龙敬 5")
            return

        # 解析参数：因为作者名中间可能有空格，取中间部分为作者名，最后一部分为数量
        try:
            order = int(parts[-1])
            author_name = " ".join(parts[1:-1])
        except ValueError:
            yield event.plain_result("❌ 数量必须是数字。")
            return

        if order < 1: order = 1

        yield event.plain_result(f"🔍 正在搜索作者 '{author_name}' 的前 {order} 部作品...")

        # 调用 Provider 获取列表 - 使用 asyncio.to_thread 包装同步操作
        total, results = await asyncio.to_thread(self.service.provider.search_author_works, author_name, order)

        if total == 0:
            yield event.plain_result(f"❌ 未找到作者 '{author_name}' 的作品。")
            return

        # 逻辑：如果只请求 1 部，显示详细图文信息
        if order == 1 and results:
            comic_id = results[0][0]
            # 复用 Service 的获取详情逻辑
            info, cover_path = await self.service.get_comic_info(comic_id)
            if info:
                components = [Plain(f"🎨 作者 {author_name} 的最新作品:\n\n" + info.to_display_string())]
                if cover_path:
                    components.append(Image.fromFileSystem(cover_path))
                yield event.chain_result(components)
                return

        # 逻辑：如果请求多部，显示列表
        msg_lines = [f"🎨 作者 {author_name} 共有 {total} 部作品 (显示前 {len(results)} 部):"]
        for i, (cid, title) in enumerate(results):
            msg_lines.append(f"{i + 1}. 🆔{cid}: {title}")

        yield event.plain_result("\n".join(msg_lines))

    @filter.command("jmblackin")
    async def cmd_black_in(self, event: AstrMessageEvent, comic_id: str):
        """加入黑名单: /jmblackin [ID]"""
        await asyncio.to_thread(self.service.db.update_comic_is_backlist, comic_id=comic_id,is_backlist="1")
        if not self.cfg.survival_mode:
            yield event.plain_result(f"✅ 已将漫画 [{comic_id}] 加入黑名单")

    @filter.command("jmblackout")
    async def cmd_black_out(self, event: AstrMessageEvent, comic_id: str):
        """加入黑名单: /jmblackout [ID]"""
        await asyncio.to_thread(self.service.db.update_comic_is_backlist, comic_id=comic_id,is_backlist="0")
        if not self.cfg.survival_mode:
            yield event.plain_result(f"✅ 已将漫画 [{comic_id}] 移出黑名单")

    @filter.command("jmhis")
    async def cmd_history(self, event: AstrMessageEvent):
        """查询下载历史: /jmhis [ID]"""
        if self.cfg.survival_mode:
            return
        args = event.message_str.strip().split()
        if len(args) < 2:
            yield event.plain_result("请提供漫画ID，例如：/jmhis 12345")
            return

        comic_id = args[1]

        yield await self._history(event, comic_id)

    @filter.command("jmupdate")
    async def cmd_update_jmcomic(self, event: AstrMessageEvent):
        """强制更新jmcomic到最新版本: /jmupdate"""
        if not self.cfg.survival_mode:
            yield event.plain_result("⏳ 正在检查并更新 jmcomic 库...")

        try:
            # 使用 pip 安装最新版本的 jmcomic
            result = await asyncio.to_thread(
                subprocess.run,
                [sys.executable, "-m", "pip", "install", "--upgrade", "jmcomic"],
                capture_output=True,
                text=True,
                timeout=120  # 设置超时时间为120秒
            )

            if result.returncode == 0:
                # 获取安装的版本信息
                version_result = await asyncio.to_thread(
                    subprocess.run,
                    [sys.executable, "-m", "pip", "show", "jmcomic"],
                    capture_output=True,
                    text=True
                )

                version_info = "未知版本"
                for line in version_result.stdout.split('\n'):
                    if line.startswith('Version:'):
                        version_info = line.split(':', 1)[1].strip()
                        break

                if not self.cfg.survival_mode:
                    yield event.plain_result(f"✅ jmcomic 已成功更新至最新版本: {version_info}")
                logger.info(f"jmcomic 已更新至版本: {version_info}")
            else:
                error_msg = result.stderr if result.stderr else "未知错误"
                yield event.plain_result(f"❌ 更新 jmcomic 失败: {error_msg}")
                logger.error(f"更新 jmcomic 失败: {error_msg}")

        except subprocess.TimeoutExpired:
            yield event.plain_result("❌ 更新操作超时，请稍后重试")
            logger.error("更新 jmcomic 超时")
        except Exception as e:
            yield event.plain_result(f"❌ 更新过程中发生异常: {str(e)}")
            logger.error(f"更新 jmcomic 时发生异常: {e}")

    @filter.llm_tool("jmhis")
    async def tool_history(self, event: AstrMessageEvent, comic_id: str) -> MessageEventResult:
        '''查询漫画的下载历史

        Args:
            comic_id(string): 漫画id
        '''
        if self.cfg.survival_mode:
            return
        yield await self._history(event, comic_id)

    async def _history(self, event, comic_id):
        # 查询下载历史
        history_records = await asyncio.to_thread(
            self.service.db.get_download_history_by_comic, comic_id
        )

        if not history_records:
            return event.plain_result(f"❌ 没有找到漫画 [{comic_id}] 的下载历史记录")

        # 格式化输出
        msg_lines = [f"📚 漫画 [{comic_id}] 的下载历史 (共{len(history_records)}条):\n"]
        for user_name, download_time in history_records:
            # 如果用户名为空或None，显示为匿名用户
            user_display = user_name if user_name else "匿名用户"
            msg_lines.append(f"• {user_display} - {download_time}")
        return event.plain_result("\n".join(msg_lines))
