import aiohttp
from astrbot.api import logger


async def post_to_discord(comic_id, comic_title, comic_info, tags, cover_path, pdf_path, api_url):
    payload = {
        "comic_id": comic_id,
        "title": comic_title,
        "content": comic_info,
        "cover": cover_path,
        "tags": tags,
        "attachment": [pdf_path],
    }
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.post(api_url, json=payload) as response:
                if 200 <= response.status < 300:
                    logger.info(f"已推送漫画 [{comic_id}] 到 Discord")
                else:
                    logger.error(f"Discord 推送失败，HTTP {response.status}")
    except Exception as exc:
        logger.error(f"Discord 推送失败 ({type(exc).__name__})")
