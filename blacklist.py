import json
import aiofiles
from datetime import datetime
from typing import List, Dict, Optional
import config

class BlacklistManager:
    def __init__(self):
        self.blacklist_file = config.BLACKLIST_FILE
    
    async def load_blacklist(self) -> Dict:
        try:
            async with aiofiles.open(self.blacklist_file, 'r', encoding='utf-8') as f:
                content = await f.read()
                return json.loads(content) if content else {"users": []}
        except FileNotFoundError:
            return {"users": []}
        except json.JSONDecodeError:
            return {"users": []}
    
    async def save_blacklist(self, data: Dict):
        async with aiofiles.open(self.blacklist_file, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(data, indent=2, ensure_ascii=False))
    
    async def add_user(self, user_id: int, username: str = None, reason: str = None) -> bool:
        data = await self.load_blacklist()
        
        for user in data["users"]:
            if user["id"] == user_id:
                return False
        
        user_data = {
            "id": user_id,
            "username": username,
            "reason": reason,
            "added_at": datetime.now().isoformat()
        }
        
        data["users"].append(user_data)
        await self.save_blacklist(data)
        return True
    
    async def remove_user(self, user_id: int) -> bool:
        data = await self.load_blacklist()
        original_count = len(data["users"])
        data["users"] = [user for user in data["users"] if user["id"] != user_id]
        
        if len(data["users"]) < original_count:
            await self.save_blacklist(data)
            return True
        return False
    
    async def get_user(self, user_id: int) -> Optional[Dict]:
        data = await self.load_blacklist()
        for user in data["users"]:
            if user["id"] == user_id:
                return user
        return None
    
    async def get_all_users(self) -> List[Dict]:
        data = await self.load_blacklist()
        return data["users"]
    
    async def is_blacklisted(self, user_id: int) -> bool:
        user = await self.get_user(user_id)
        return user is not None
