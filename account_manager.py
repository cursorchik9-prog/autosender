import json
import aiofiles
import os
from typing import List, Dict, Optional
from datetime import datetime

class AccountManager:
    def __init__(self):
        self.accounts_dir = "accounts"
        self.ensure_accounts_dir()
    
    def ensure_accounts_dir(self):
        """Создает директорию для аккаунтов если её нет"""
        if not os.path.exists(self.accounts_dir):
            os.makedirs(self.accounts_dir)
    
    def get_user_file(self, user_id: int) -> str:
        """Получает путь к файлу пользователя"""
        return os.path.join(self.accounts_dir, f"user_{user_id}.json")
    
    async def load_user_accounts(self, user_id: int) -> Dict:
        """Загружает аккаунты пользователя"""
        try:
            user_file = self.get_user_file(user_id)
            async with aiofiles.open(user_file, 'r', encoding='utf-8') as f:
                content = await f.read()
                return json.loads(content) if content else {"accounts": []}
        except FileNotFoundError:
            return {"accounts": []}
        except json.JSONDecodeError:
            return {"accounts": []}
    
    async def save_user_accounts(self, user_id: int, data: Dict):
        """Сохраняет аккаунты пользователя"""
        user_file = self.get_user_file(user_id)
        async with aiofiles.open(user_file, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(data, indent=2, ensure_ascii=False))
    
    async def add_account(self, user_id: int, phone: str, session_name: str) -> bool:
        """Добавляет новый аккаунт пользователю"""
        data = await self.load_user_accounts(user_id)
        
        # Проверяем, нет ли уже такого номера
        for account in data["accounts"]:
            if account["phone"] == phone:
                return False
        
        account_data = {
            "phone": phone,
            "session_name": session_name,
            "added_at": datetime.now().isoformat(),
            "is_active": True
        }
        
        data["accounts"].append(account_data)
        await self.save_user_accounts(user_id, data)
        return True
    
    async def remove_account(self, user_id: int, phone: str) -> bool:
        """Удаляет аккаунт пользователя"""
        data = await self.load_user_accounts(user_id)
        original_count = len(data["accounts"])
        
        # Удаляем аккаунт и файл сессии
        for account in data["accounts"][:]:
            if account["phone"] == phone:
                session_file = f"{account['session_name']}.session"
                if os.path.exists(session_file):
                    try:
                        os.remove(session_file)
                    except:
                        pass
                data["accounts"].remove(account)
                break
        
        if len(data["accounts"]) < original_count:
            await self.save_user_accounts(user_id, data)
            return True
        return False
    
    async def get_user_accounts(self, user_id: int) -> List[Dict]:
        """Получает список аккаунтов пользователя"""
        data = await self.load_user_accounts(user_id)
        return data["accounts"]
    
    async def get_account_by_phone(self, user_id: int, phone: str) -> Optional[Dict]:
        """Получает аккаунт по номеру телефона"""
        accounts = await self.get_user_accounts(user_id)
        for account in accounts:
            if account["phone"] == phone:
                return account
        return None
    
    async def set_active_account(self, user_id: int, phone: str) -> bool:
        """Устанавливает активный аккаунт"""
        data = await self.load_user_accounts(user_id)
        
        # Сначала деактивируем все аккаунты
        for account in data["accounts"]:
            account["is_active"] = False
        
        # Активируем выбранный
        for account in data["accounts"]:
            if account["phone"] == phone:
                account["is_active"] = True
                await self.save_user_accounts(user_id, data)
                return True
        
        return False
    
    async def get_active_account(self, user_id: int) -> Optional[Dict]:
        """Получает активный аккаунт пользователя"""
        accounts = await self.get_user_accounts(user_id)
        for account in accounts:
            if account.get("is_active", False):
                return account
        return None
    
    async def has_accounts(self, user_id: int) -> bool:
        """Проверяет, есть ли у пользователя аккаунты"""
        accounts = await self.get_user_accounts(user_id)
        return len(accounts) > 0
