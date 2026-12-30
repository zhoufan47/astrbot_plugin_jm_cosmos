from typing import Literal

from pydantic import BaseModel, Field


class PluginConfig(BaseModel):
    mode: Literal["html", "api"] = "html"
    domain_list: list[str] = Field(default_factory=lambda: ["jmcomic-zzz.one"])
    proxy: str = ""
    avs_cookie: str = Field(default="", repr=False)
    is_jm_login: bool = False
    jm_username: str = ""
    jm_passwd: str = Field(default="", repr=False)
    max_threads: int = Field(default=10, ge=1, le=50)
    debug_mode: bool = False
    show_cover: bool = True
    survival_mode: bool = False
    is_discord_post: bool = False
    discord_poster_api_url: str = ""
    output_mode: Literal["PDF", "PDF+ZIP"] = "PDF"
    pdf_password: str = Field(default="123", repr=False)
    llm_provider_id: str = ""
    art_style_evaluate_enabled: bool = True
    art_style_llm_provider_id: str = ""

    @classmethod
    def from_dict(cls, data: dict):
        values = dict(data)
        if "discord_poster_api_url" not in values and "discord_post_api_url" in values:
            values["discord_poster_api_url"] = values["discord_post_api_url"]
        for key in ("proxy", "avs_cookie", "jm_username", "discord_poster_api_url",
                    "llm_provider_id", "art_style_llm_provider_id"):
            values[key] = (values.get(key) or "").strip()
        for key in ("jm_passwd", "pdf_password"):
            if key in values and values[key] is None:
                values[key] = ""
        if "domain_list" in values:
            domains = values["domain_list"] or []
            if isinstance(domains, str):
                domains = domains.split(",")
            values["domain_list"] = [
                d.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
                for d in domains if d.strip()
            ]
        return cls(**values)

    @property
    def cookies(self) -> dict[str, str]:
        if self.is_jm_login or not self.avs_cookie:
            return {}
        if "=" not in self.avs_cookie.rstrip("=") and not self.avs_cookie.startswith("AVS="):
            return {"AVS": self.avs_cookie}
        cookies = {}
        for item in self.avs_cookie.split(";"):
            key, sep, value = item.strip().partition("=")
            if sep and key:
                cookies[key.strip()] = value.strip()
        return cookies

    @property
    def discord_enabled(self) -> bool:
        return not self.survival_mode and self.is_discord_post and bool(self.discord_poster_api_url)

    @property
    def evaluation_enabled(self) -> bool:
        return not self.survival_mode and self.art_style_evaluate_enabled
