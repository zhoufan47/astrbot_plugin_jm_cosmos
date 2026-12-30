"""Offline integration tests. No JM account or running bot is required."""
import importlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import jmcomic
import pikepdf
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
main = importlib.import_module(f"{ROOT.name}.main")
storage = importlib.import_module(f"{ROOT.name}.storage")
PluginConfig = main.PluginConfig


class ConfigTests(unittest.TestCase):
    def test_defaults_match_panel(self):
        schema = json.loads((ROOT / "_conf_schema.json").read_text())
        defaults = {key: value["default"] for key, value in schema.items()}
        self.assertEqual(PluginConfig.from_dict({}).model_dump(), defaults)

    def test_legacy_config(self):
        original = {"domain_list": " https://a.test/, b.test ,", "discord_post_api_url": " old "}
        cfg = PluginConfig.from_dict(original)
        self.assertEqual(cfg.domain_list, ["a.test", "b.test"])
        self.assertEqual(cfg.discord_poster_api_url, "old")
        self.assertIsInstance(original["domain_list"], str)
        self.assertEqual(PluginConfig.from_dict(dict(original, discord_poster_api_url="")).discord_poster_api_url, "")
        self.assertEqual(PluginConfig(avs_cookie="token").cookies, {"AVS": "token"})


class PluginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plugin = object.__new__(main.JMCosmosPlugin)
        self.plugin.context = Mock()
        self.event = Mock(unified_msg_origin="test")
        self.event.plain_result.side_effect = lambda text: text
        self.event.chain_result.side_effect = lambda chain: chain
        self.event.get_sender_id.return_value = "42"
        self.event.get_sender_name.return_value = "tester"

    def setup_service(self, **options):
        self.plugin.cfg = cfg = PluginConfig.from_dict(options)
        with patch.object(storage.StarTools, "get_data_dir", return_value=self.root):
            self.plugin.service = self.service = main.JMCosmosService(cfg, "test", str(self.root / "test.db"))
        self.provider = self.service.provider
        self.addCleanup(self.provider.close)
        return self.provider.option

    def test_cookie_and_domain(self):
        option = self.setup_service(domain_list=["one.test", "two.test"], proxy="http://proxy.test",
                                    avs_cookie="AVS=token==; key=other", jm_username="a", jm_passwd="b",
                                    max_threads=3)
        self.assertEqual(option.client.domain, ["one.test", "two.test"])
        self.assertEqual(option.resolve_auth_cookies(), {"AVS": "token==", "key": "other"})
        self.assertEqual(option.client.postman.meta_data.proxies.https, "http://proxy.test")
        self.assertFalse(option.auth.username)
        self.assertEqual(option.download.threading.image, 3)
        self.assertEqual(option.download.threading.photo, 1)
        self.assertIsNotNone(self.provider.client)

    def test_api_and_login(self):
        with patch.object(jmcomic.JmOption, "login_with_option_auth") as login, \
             patch.object(jmcomic.JmOption, "new_jm_client"):
            option = self.setup_service(mode="api", is_jm_login=True, jm_username="a",
                                        jm_passwd="b", avs_cookie="unused")
            login.assert_called_once_with(force=True)
            self.assertEqual(option.auth.username, "a")
            self.assertFalse(option.resolve_auth_cookies())
            self.assertEqual(option.client.domain, [])
            login.side_effect = ValueError
            self.assertFalse(self.provider.login_with_credentials("wrong", "wrong"))
            self.assertIs(self.provider.option, option)
            self.assertEqual(self.plugin.cfg.jm_username, "a")

    def test_api_initialization_retry_and_reuse(self):
        client = Mock()
        module = jmcomic.JmModuleConfig
        failure = jmcomic.RequestRetryAllFailException("failed /setting", {})
        with patch.object(module, "DOMAIN_API_UPDATED_LIST", ["updated.test"], create=True), \
             patch.object(jmcomic.JmOption, "new_jm_client", side_effect=[failure, client]) as new:
            option = self.setup_service(mode="api", proxy="http://proxy.test")
            self.assertIs(self.provider.client, client)
            self.assertIs(option.build_jm_client(), client)
            self.assertEqual(new.call_count, 2)
            self.assertEqual(new.call_args.kwargs["domain_list"], [*module.DOMAIN_API_LIST, "updated.test"])
            self.assertEqual(option.client.impl, "api")

    async def test_api_failure_reports_cause_without_secrets(self):
        with patch.object(jmcomic.JmOption, "new_jm_client", side_effect=TimeoutError("private-token")):
            self.setup_service(mode="api", survival_mode=True)
            results = [r async for r in self.plugin.cmd_download(self.event, "123")]
        self.assertIn("API", results[0])
        self.assertIn("连接超时", results[0])
        self.assertNotIn("private-token", results[0])

    def test_api_login_failure_does_not_retry_credentials(self):
        with patch.object(jmcomic.JmOption, "new_jm_client", return_value=Mock()), \
             patch.object(jmcomic.JmOption, "login_with_option_auth", autospec=True,
                          side_effect=TimeoutError("private-token")) as login:
            self.setup_service(mode="api", is_jm_login=True, jm_username="user", jm_passwd="pass")
            self.assertIsNone(self.provider.client)
            login.assert_called_once()

    def test_provider_fallback(self):
        self.plugin.cfg = PluginConfig(art_style_llm_provider_id="art", llm_provider_id="general")
        context = self.plugin.context
        context.get_provider_by_id.side_effect = {"art": None, "general": "fallback"}.get
        self.assertEqual(self.plugin._llm_provider(self.event, art_style=True), "fallback")
        self.plugin.cfg.llm_provider_id = ""
        self.plugin._llm_provider(self.event)
        context.get_using_provider.assert_called_once_with("test")

    @staticmethod
    def offline_client():
        client = Mock()
        client.get_album_detail.return_value = jmcomic.JmAlbumDetail(
            "123", "1", "sample", [], 1, "2026", "2026", "0", "0", 0, [], [], [], [])
        def check_photo(photo):
            photo.page_arr = ["001.jpg"]
            photo.data_original_domain = "images.test"
        client.check_photo.side_effect = check_photo
        client.download_by_image_detail.side_effect = lambda image, path, **kw: Image.new("RGB", (64, 64)).save(path)
        return client

    async def test_silent_zip_and_encryption(self):
        self.setup_service(survival_mode=True, output_mode="PDF+ZIP", pdf_password="secret",
                           is_discord_post=True, discord_poster_api_url="https://example.test/")
        self.service.get_cover = AsyncMock()
        with patch.object(jmcomic.JmOption, "build_jm_client", return_value=self.offline_client()), \
             patch.object(main.discordPoster, "post_to_discord") as post:
            for handler in (self.plugin.cmd_download, self.plugin.tool_download):
                results = [r async for r in handler(self.event, "123")]
                self.assertEqual(len(results), 1, results)
                self.assertIsInstance(results[0], list, results)
                self.assertEqual(results[0][0].name, "123.zip")
            post.assert_not_called()
        self.service.get_cover.assert_not_awaited()
        with zipfile.ZipFile(self.root / "pdfs/123.zip") as archive:
            self.assertEqual(archive.namelist(), ["123.pdf"])
            archive.extract("123.pdf", self.root)
        with pikepdf.open(self.root / "123.pdf", password="secret") as pdf:
            self.assertTrue(pdf.is_encrypted)
            self.assertEqual(len(pdf.pages), 1)
        self.assertEqual(self.service.db.get_comic_by_id("123").DownloadCount, 2)
        self.assertEqual(self.service.db.get_comic_download_count("123"), 2)

    async def test_pdf_and_discord(self):
        self.setup_service(pdf_password="", is_discord_post=True, art_style_evaluate_enabled=False,
                           discord_poster_api_url="https://example.test/")
        self.service.get_cover = AsyncMock(return_value=None)
        with patch.object(jmcomic.JmOption, "build_jm_client", return_value=self.offline_client()), \
             patch.object(main.discordPoster, "post_to_discord") as post:
            results = [r async for r in self.plugin.cmd_download(self.event, "123")]
            self.assertIsInstance(results[-1], list, results)
            self.assertEqual(results[-1][0].name, "123.pdf")
            self.assertEqual(post.await_args.kwargs["api_url"], "https://example.test/")
        with pikepdf.open(self.root / "pdfs/123.pdf") as pdf:
            self.assertFalse(pdf.is_encrypted)
        self.plugin.context.get_using_provider.assert_not_called()

    async def test_missing_export_rejects_old_pdf(self):
        self.setup_service(survival_mode=True)
        (self.root / "pdfs/123.pdf").write_bytes(b"stale")
        with patch.object(jmcomic, "download_album") as download:
            download.return_value.manifest.get_export_filepath_list.return_value = []
            results = [r async for r in self.plugin.cmd_download(self.event, "123")]
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].startswith("❌"))
        self.assertEqual(self.service.db.get_comic_download_count("123"), 0)

    async def test_cover_disabled(self):
        self.setup_service(show_cover=False)
        self.provider.download_cover = Mock()
        self.provider.client = self.offline_client()
        self.provider.client.search_site.return_value.iter_id_title.return_value = [("123", "sample")]
        self.event.message_str = "/jmsearch sample"
        for stream in (self.plugin.cmd_search(self.event), self.plugin.cmd_info(self.event, "123")):
            results = [r async for r in stream]
            self.assertTrue(results)
            self.assertNotIn([], results)
        self.provider.download_cover.assert_not_called()

    async def test_search_cover_and_selection(self):
        self.setup_service(show_cover=True)
        client = self.provider.client = self.offline_client()
        client.search_site.return_value.iter_id_title.return_value = [("123", "sample")]
        client.download_album_cover.side_effect = lambda cid, path: Image.new("RGB", (64, 64)).save(path)
        for command in ("/jmsearch sample", "/jmsearch sample 1"):
            self.event.message_str = command
            results = [r async for r in self.plugin.cmd_search(self.event)]
            self.assertIsInstance(results[-1][-1], main.Image)
        self.assertTrue((self.root / "covers/123.jpg").is_file())

    async def test_manual_login_uses_saved_credentials(self):
        self.setup_service(jm_username="saved", jm_passwd="password", avs_cookie="old")
        self.event.message_str = "/jmlogin"
        with patch.object(jmcomic.JmOption, "login_with_option_auth") as login:
            results = [r async for r in self.plugin.cmd_login(self.event)]
            login.assert_called_once_with(force=True)
        self.assertTrue(results[-1].startswith("✅"))
        self.assertTrue(self.plugin.cfg.is_jm_login)
        self.assertFalse(self.provider.option.resolve_auth_cookies())

    async def test_debug_log_switch(self):
        self.setup_service()
        with patch.object(jmcomic, "download_album", side_effect=RuntimeError("test failure")):
            for enabled in (False, True):
                self.plugin.cfg.debug_mode = enabled
                result = await self.provider.download_comic_async("123")
                self.assertFalse(result.success)
                self.assertEqual(bool(list((self.root / "logs").glob("err_123_*"))), enabled)


class DomainTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "config.json"
        self.config = main.AstrBotConfig(
            str(self.path), default_config={"domain_list": ["old.test"], "avs_cookie": "token"}
        )
        context = Mock()
        context.get_config.return_value = {}
        self.plugin = main.JMCosmosPlugin(context, self.config)
        with patch.object(storage.StarTools, "get_data_dir", return_value=Path(tmp.name)):
            self.plugin.service = main.JMCosmosService(self.plugin.cfg, "test", tmp.name + "/test.db")
        self.provider = self.plugin.service.provider
        self.addCleanup(self.provider.close)
        self.event = Mock()
        self.event.plain_result.side_effect = lambda text: text

    async def run_command(self, domains):
        with patch.object(main, "discover_domains", return_value=domains):
            return [r async for r in self.plugin.cmd_domain(self.event)]

    async def test_save_and_refresh_clients(self):
        old = self.provider.option.build_jm_client()
        replies = await self.run_command(["jm1.test", "jm2.test"])
        self.assertTrue(replies[-1].startswith("✅"), replies)
        saved = json.loads(self.path.read_text(encoding="utf-8-sig"))
        self.assertEqual(saved, {"domain_list": ["jm1.test", "jm2.test"], "avs_cookie": "token"})
        self.assertEqual(self.plugin.cfg.domain_list, saved["domain_list"])
        self.assertEqual(self.provider.client.get_domain_list(), saved["domain_list"])
        self.assertEqual(self.provider.option.build_jm_client().get_domain_list(), saved["domain_list"])
        self.assertEqual(self.provider.option.resolve_auth_cookies(), {"AVS": "token"})
        self.assertEqual(old.get_domain_list(), ["old.test"])

    async def test_no_results_and_write_failure(self):
        old_client = self.provider.client
        original = self.path.read_bytes()
        self.plugin.cfg.survival_mode = True
        empty = await self.run_command([])
        self.assertEqual(len(empty), 1)
        self.assertTrue(empty[0].startswith("❌"))
        with patch.object(main.AstrBotConfig, "save_config", side_effect=OSError), \
             patch.object(main.logger, "exception"):
            replies = await self.run_command(["jm1.test"])
        self.assertTrue(replies[-1].startswith("❌"))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.config["domain_list"], ["old.test"])
        self.assertEqual(self.plugin.cfg.domain_list, ["old.test"])
        self.assertIs(self.provider.client, old_client)

    async def test_legacy_update_and_invalid_action(self):
        with patch.object(main, "discover_domains", return_value=["jm1.test"]) as discover:
            invalid = [r async for r in self.plugin.cmd_domain(self.event, "invalid")]
            self.assertTrue(invalid[0].startswith("❌"))
            discover.assert_not_called()
            replies = [r async for r in self.plugin.cmd_domain(self.event, "update")]
            self.assertTrue(replies[-1].startswith("✅"))
            discover.assert_called_once()

    async def test_api_keeps_client(self):
        self.plugin.cfg.mode = "api"
        self.plugin.cfg.survival_mode = True
        before = self.provider.option, self.provider.client
        self.assertEqual(await self.run_command(["jm1.test"]), [])
        self.assertEqual(self.config["domain_list"], ["jm1.test"])
        self.assertEqual((self.provider.option, self.provider.client), before)

    def test_discovery_filters_and_deduplicates(self):
        discovery = importlib.import_module(f"{ROOT.name}.domain_discovery")
        module = jmcomic.JmModuleConfig
        def get(url, **kwargs):
            if url == "https://bad.test/":
                raise TimeoutError
            if url == "https://blocked.test/":
                return Mock(status_code=403, url=url)
            if url == "https://empty.test/":
                return Mock(status_code=200, url=url, text="captcha")
            return Mock(status_code=200, url=url, text='<a href="/album/123">sample</a>')

        with patch.object(module, "get_html_domain_all", return_value=[
            "JM1.test", "jm1.test/", "jm365.test/app", "bad.test", "empty.test", "blocked.test",
        ]), patch.object(module, "get_html_domain", return_value="jm2.test"), \
             patch.object(discovery.requests.Session, "get", side_effect=get) as request:
            self.assertEqual(discovery.discover_domains("http://proxy.test"), ["jm1.test", "jm2.test"])
            self.assertEqual(request.call_count, 5)

    def test_fallback_to_redirect(self):
        discovery = importlib.import_module(f"{ROOT.name}.domain_discovery")
        with patch.object(jmcomic.JmModuleConfig, "get_html_domain_all", side_effect=TimeoutError), \
             patch.object(jmcomic.JmModuleConfig, "get_html_domain", return_value="jm.test"), \
             patch.object(discovery, "_available", return_value=True) as check:
            self.assertEqual(discovery.discover_domains("http://proxy.test"), ["jm.test"])
            check.assert_called_once_with("jm.test", "http://proxy.test")
