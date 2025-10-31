import random
import aiohttp
from typing import Optional
import config
from proxy_manager import ProxyManager

class AntiDetection:
    def __init__(self):
        self.proxy_manager = ProxyManager()

    @staticmethod
    def get_random_user_agent() -> str:
        return random.choice(config.USER_AGENTS)

    async def get_proxy_config(self) -> Optional[dict]:
        proxy_data = await self.proxy_manager.load_proxy()
        if not proxy_data or not proxy_data.get('url'):
            return None

        proxy_config = {"proxy": proxy_data['url']}

        if proxy_data.get('username') and proxy_data.get('password'):
            proxy_config["proxy_auth"] = aiohttp.BasicAuth(
                proxy_data['username'],
                proxy_data['password']
            )

        return proxy_config

async def get_user_info(username_or_id: str, anti_detection: AntiDetection) -> Optional[dict]:
    """Получение информации о пользователе через Telegram API"""
    headers = {
        "User-Agent": AntiDetection.get_random_user_agent(),
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "DNT": "1",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
    }

    proxy_config = await anti_detection.get_proxy_config()

    try:
        async with aiohttp.ClientSession(headers=headers) as session:
            kwargs = {}
            if proxy_config:
                kwargs.update(proxy_config)

            # Здесь можно добавить логику для получения информации о пользователе
            # через публичные API или другие методы
            return None
    except Exception:
        return None

def parse_user_input(text: str) -> tuple[Optional[str], Optional[int]]:
    """Парсинг ввода пользователя для извлечения username или ID"""
    text = text.strip()

    # Если начинается с @, это username
    if text.startswith('@'):
        return text[1:], None

    # Если это число, это ID
    try:
        user_id = int(text)
        return None, user_id
    except ValueError:
        # Если не число и не начинается с @, возможно это username без @
        return text, None

def format_user_display(user_data: dict) -> str:
    """Форматирование отображения пользователя"""
    user_id = user_data.get("id")
    username = user_data.get("username")

    if username:
        return f"@{username} (ID: {user_id})"
    else:
        return f"ID: {user_id}"
