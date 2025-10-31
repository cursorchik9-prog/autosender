import json
import aiofiles
from typing import Optional, Dict
import config

class ProxyManager:
    def __init__(self):
        self.proxy_file = config.PROXY_FILE
    
    async def load_proxy(self) -> Optional[Dict]:
        try:
            async with aiofiles.open(self.proxy_file, 'r', encoding='utf-8') as f:
                content = await f.read()
                data = json.loads(content) if content else {}
                return data.get('proxy')
        except FileNotFoundError:
            return None
        except json.JSONDecodeError:
            return None
    
    async def save_proxy(self, proxy_data: Optional[Dict]):
        data = {"proxy": proxy_data}
        async with aiofiles.open(self.proxy_file, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(data, indent=2, ensure_ascii=False))
    
    async def set_proxy(self, url: str, username: str = None, password: str = None) -> bool:
        try:
            proxy_data = {
                "url": url,
                "username": username,
                "password": password
            }
            await self.save_proxy(proxy_data)
            return True
        except Exception:
            return False
    
    async def remove_proxy(self) -> bool:
        try:
            await self.save_proxy(None)
            return True
        except Exception:
            return False
    
    async def get_proxy_info(self) -> str:
        proxy = await self.load_proxy()
        if not proxy:
            return "❌ Прокси не настроен"
        
        info = f"✅ Прокси: {proxy['url']}"
        if proxy.get('username'):
            info += f"\n👤 Логин: {proxy['username']}"
        return info
