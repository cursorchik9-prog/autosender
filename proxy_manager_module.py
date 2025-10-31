import asyncio
import logging
import re
from typing import Optional, Dict, Any
from aiogram import types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
import aiohttp
import socket

class ProxyStates(StatesGroup):
    waiting_for_proxy = State()

class ProxyManagerModule:
    def __init__(self):
        self.proxy_storage = {}  # Временное хранилище прокси {user_id: proxy_data}
    
    def get_proxy_keyboard(self) -> InlineKeyboardMarkup:
        """Клавиатура управления прокси"""
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить прокси", callback_data="add_proxy")],
            [InlineKeyboardButton(text="🔍 Проверить прокси", callback_data="check_proxy")],
            [InlineKeyboardButton(text="❌ Удалить прокси", callback_data="remove_proxy")],
            [InlineKeyboardButton(text="📋 Показать прокси", callback_data="show_proxy")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_accounts")]
        ])
        return keyboard
    
    def get_back_keyboard(self) -> InlineKeyboardMarkup:
        """Клавиатура возврата"""
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Назад", callback_data="proxy_menu")]
        ])
        return keyboard
    
    async def delete_and_send(self, message: types.Message, text: str, keyboard: InlineKeyboardMarkup):
        """Удаляет сообщение и отправляет новое"""
        try:
            await message.delete()
        except:
            pass
        return await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
    
    def parse_proxy(self, proxy_string: str) -> Optional[Dict[str, Any]]:
        """Парсинг строки прокси"""
        proxy_string = proxy_string.strip()
        
        # Поддерживаемые форматы:
        # ip:port
        # ip:port:username:password
        # socks5://ip:port
        # socks5://username:password@ip:port
        
        # Убираем протокол если есть
        if proxy_string.startswith('socks5://'):
            proxy_string = proxy_string[9:]
        
        # Проверяем формат с авторизацией в URL
        auth_pattern = r'([^:]+):([^@]+)@([^:]+):(\d+)'
        auth_match = re.match(auth_pattern, proxy_string)
        
        if auth_match:
            username, password, host, port = auth_match.groups()
            return {
                'type': 'socks5',
                'host': host,
                'port': int(port),
                'username': username,
                'password': password
            }
        
        # Проверяем простой формат ip:port:username:password
        parts = proxy_string.split(':')
        if len(parts) == 4:
            host, port, username, password = parts
            try:
                return {
                    'type': 'socks5',
                    'host': host,
                    'port': int(port),
                    'username': username,
                    'password': password
                }
            except ValueError:
                return None
        
        # Проверяем формат ip:port
        elif len(parts) == 2:
            host, port = parts
            try:
                return {
                    'type': 'socks5',
                    'host': host,
                    'port': int(port),
                    'username': None,
                    'password': None
                }
            except ValueError:
                return None
        
        return None
    
    async def check_proxy_connection(self, proxy_data: Dict[str, Any]) -> tuple[bool, str]:
        """Проверка подключения к прокси"""
        try:
            import aiohttp_socks
            
            # Формируем URL прокси
            if proxy_data['username'] and proxy_data['password']:
                proxy_url = f"socks5://{proxy_data['username']}:{proxy_data['password']}@{proxy_data['host']}:{proxy_data['port']}"
            else:
                proxy_url = f"socks5://{proxy_data['host']}:{proxy_data['port']}"
            
            # Создаем коннектор с прокси
            connector = aiohttp_socks.ProxyConnector.from_url(proxy_url)
            
            # Тестируем подключение
            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
                async with session.get('https://httpbin.org/ip') as response:
                    if response.status == 200:
                        data = await response.json()
                        proxy_ip = data.get('origin', 'Unknown')
                        return True, f"Прокси работает! IP: {proxy_ip}"
                    else:
                        return False, f"Ошибка HTTP: {response.status}"
        
        except ImportError:
            # Если aiohttp_socks не установлен, используем простую проверку сокета
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(5)
                result = sock.connect_ex((proxy_data['host'], proxy_data['port']))
                sock.close()
                
                if result == 0:
                    return True, "Прокси доступен (базовая проверка)"
                else:
                    return False, "Прокси недоступен"
            except Exception as e:
                return False, f"Ошибка подключения: {str(e)}"
        
        except Exception as e:
            return False, f"Ошибка проверки: {str(e)}"
    
    def format_proxy_info(self, proxy_data: Dict[str, Any]) -> str:
        """Форматирование информации о прокси"""
        if not proxy_data:
            return "❌ <b>Прокси не настроен</b>"
        
        host = proxy_data['host']
        port = proxy_data['port']
        auth = ""
        
        if proxy_data.get('username'):
            auth = f"\n👤 Логин: <code>{proxy_data['username']}</code>"
        
        return f"🌐 <b>SOCKS5 Прокси</b>\n📡 <code>{host}:{port}</code>{auth}"
    
    async def show_proxy_menu(self, callback: types.CallbackQuery, state: FSMContext):
        """Показать меню управления прокси"""
        user_id = callback.from_user.id
        proxy_data = self.proxy_storage.get(user_id)
        
        text = "🌐 <b>Управление прокси</b>\n\n"
        text += "Настройка SOCKS5 прокси для подключения к Telegram\n\n"
        
        if proxy_data:
            text += f"<b>Текущий прокси:</b>\n{self.format_proxy_info(proxy_data)}\n\n"
        else:
            text += "❌ <b>Прокси не настроен</b>\n\n"
        
        text += "👇 <b>Выберите действие:</b>"
        
        await callback.message.edit_text(text, reply_markup=self.get_proxy_keyboard(), parse_mode="HTML")
        await callback.answer()
    
    async def add_proxy_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Добавление прокси"""
        text = "➕ <b>Добавление SOCKS5 прокси</b>\n\n"
        text += "Отправьте данные прокси в одном из форматов:\n\n"
        text += "<b>Поддерживаемые форматы:</b>\n"
        text += "• <code>ip:port</code>\n"
        text += "• <code>ip:port:username:password</code>\n"
        text += "• <code>socks5://ip:port</code>\n"
        text += "• <code>socks5://username:password@ip:port</code>\n\n"
        text += "<b>Пример:</b>\n"
        text += "<code>192.168.1.1:1080</code>\n"
        text += "<code>proxy.example.com:1080:user:pass</code>"
        
        await callback.message.edit_text(text, reply_markup=self.get_back_keyboard(), parse_mode="HTML")
        await state.set_state(ProxyStates.waiting_for_proxy)
        await callback.answer()
    
    async def process_proxy_input(self, message: types.Message, state: FSMContext):
        """Обработка ввода прокси"""
        user_id = message.from_user.id
        proxy_input = message.text.strip()
        
        # Парсим прокси
        proxy_data = self.parse_proxy(proxy_input)
        if not proxy_data:
            await self.delete_and_send(
                message, 
                "❌ <b>Неверный формат прокси</b>\n\nИспользуйте один из поддерживаемых форматов.", 
                self.get_back_keyboard()
            )
            return
        
        # Показываем процесс проверки
        check_msg = await self.delete_and_send(
            message,
            "🔍 <b>Проверка прокси...</b>\n\nПодождите, идет проверка подключения.",
            None
        )
        
        # Проверяем прокси
        is_working, result_message = await self.check_proxy_connection(proxy_data)
        
        if is_working:
            # Сохраняем прокси
            self.proxy_storage[user_id] = proxy_data
            
            text = "✅ <b>Прокси успешно добавлен!</b>\n\n"
            text += f"{self.format_proxy_info(proxy_data)}\n\n"
            text += f"✅ {result_message}"
            
            await check_msg.edit_text(text, reply_markup=self.get_proxy_keyboard(), parse_mode="HTML")
        else:
            text = "❌ <b>Прокси не работает</b>\n\n"
            text += f"{self.format_proxy_info(proxy_data)}\n\n"
            text += f"❌ {result_message}\n\n"
            text += "Проверьте данные и попробуйте снова."
            
            await check_msg.edit_text(text, reply_markup=self.get_back_keyboard(), parse_mode="HTML")
    
    async def check_proxy_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Проверка текущего прокси"""
        user_id = callback.from_user.id
        proxy_data = self.proxy_storage.get(user_id)
        
        if not proxy_data:
            await callback.message.edit_text(
                "❌ <b>Прокси не настроен</b>\n\nСначала добавьте прокси.",
                reply_markup=self.get_proxy_keyboard(),
                parse_mode="HTML"
            )
            await callback.answer()
            return
        
        # Показываем процесс проверки
        text = "🔍 <b>Проверка прокси...</b>\n\n"
        text += f"{self.format_proxy_info(proxy_data)}\n\n"
        text += "Подождите, идет проверка подключения..."
        
        await callback.message.edit_text(text, parse_mode="HTML")
        
        # Проверяем прокси
        is_working, result_message = await self.check_proxy_connection(proxy_data)
        
        if is_working:
            text = "✅ <b>Прокси работает!</b>\n\n"
            text += f"{self.format_proxy_info(proxy_data)}\n\n"
            text += f"✅ {result_message}"
        else:
            text = "❌ <b>Прокси не работает</b>\n\n"
            text += f"{self.format_proxy_info(proxy_data)}\n\n"
            text += f"❌ {result_message}"
        
        await callback.message.edit_text(text, reply_markup=self.get_proxy_keyboard(), parse_mode="HTML")
        await callback.answer()
    
    async def remove_proxy_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Удаление прокси"""
        user_id = callback.from_user.id
        
        if user_id in self.proxy_storage:
            del self.proxy_storage[user_id]
            text = "✅ <b>Прокси удален</b>\n\nПрокси успешно удален из настроек."
        else:
            text = "ℹ️ <b>Прокси не был настроен</b>\n\nНечего удалять."
        
        await callback.message.edit_text(text, reply_markup=self.get_proxy_keyboard(), parse_mode="HTML")
        await callback.answer()
    
    async def show_proxy_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Показать текущий прокси"""
        user_id = callback.from_user.id
        proxy_data = self.proxy_storage.get(user_id)
        
        text = "📋 <b>Информация о прокси</b>\n\n"
        
        if proxy_data:
            text += f"{self.format_proxy_info(proxy_data)}\n\n"
            text += "<b>Статус:</b> Настроен ✅"
        else:
            text += "❌ <b>Прокси не настроен</b>\n\n"
            text += "Добавьте прокси для улучшения подключения к Telegram."
        
        await callback.message.edit_text(text, reply_markup=self.get_proxy_keyboard(), parse_mode="HTML")
        await callback.answer()
    
    def get_proxy_for_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Получить прокси для пользователя"""
        return self.proxy_storage.get(user_id)
    
    def get_telethon_proxy(self, user_id: int) -> Optional[tuple]:
        """Получить прокси в формате для Telethon"""
        proxy_data = self.get_proxy_for_user(user_id)
        if not proxy_data:
            return None
        
        # Возвращаем кортеж для Telethon: (proxy_type, addr, port, rdns, username, password)
        return (
            'socks5',  # proxy_type
            proxy_data['host'],  # addr
            proxy_data['port'],  # port
            True,  # rdns
            proxy_data.get('username'),  # username
            proxy_data.get('password')   # password
        )
