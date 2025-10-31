import asyncio
import logging
import re
import os
from typing import Optional, List, Dict
from html import escape
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

# Импорты для работы с Telegram API
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import SessionPasswordNeededError

# Импорты единой системы аккаунтов
from unified_accounts import UnifiedAccountsDB, UnifiedAccount
from proxy_manager_module import ProxyManagerModule, ProxyStates

import config

# Настройки
TELETHON_API_ID = config.API_ID
TELETHON_API_HASH = config.API_HASH

class UnifiedAccountStates(StatesGroup):
    waiting_for_phone = State()
    waiting_for_code = State()
    waiting_for_2fa = State()

class UnifiedAccountManager:
    def __init__(self, bot: Bot, dp: Dispatcher, main_manager):
        self.bot = bot
        self.dp = dp
        self.main_manager = main_manager
        self.pending_clients: Dict[int, TelegramClient] = {}

        # Инициализируем прокси-менеджер
        self.proxy_manager = ProxyManagerModule()

        # Регистрируем обработчики
        self.register_handlers()

    def register_handlers(self):
        """Регистрация обработчиков для управления аккаунтами"""
        self.dp.callback_query(F.data == "add_account")(self.add_account_callback)
        self.dp.callback_query(F.data.startswith("select_account_"))(self.select_account_callback)
        self.dp.callback_query(F.data.startswith("choose_function_"))(self.choose_function_callback)
        self.dp.callback_query(F.data.startswith("delete_unified_account_"))(self.delete_account_callback)
        self.dp.callback_query(F.data.startswith("confirm_delete_unified_"))(self.confirm_delete_account_callback)

        # Обработчики прокси
        self.dp.callback_query(F.data == "proxy_menu")(self.proxy_manager.show_proxy_menu)
        self.dp.callback_query(F.data == "add_proxy")(self.proxy_manager.add_proxy_callback)
        self.dp.callback_query(F.data == "check_proxy")(self.proxy_manager.check_proxy_callback)
        self.dp.callback_query(F.data == "remove_proxy")(self.proxy_manager.remove_proxy_callback)
        self.dp.callback_query(F.data == "show_proxy")(self.proxy_manager.show_proxy_callback)
        self.dp.callback_query(F.data == "back_to_accounts")(self.back_to_accounts_callback)

        # Обработчики состояний
        self.dp.message(StateFilter(UnifiedAccountStates.waiting_for_phone))(self.process_phone)
        self.dp.message(StateFilter(UnifiedAccountStates.waiting_for_code))(self.process_code)
        self.dp.message(StateFilter(UnifiedAccountStates.waiting_for_2fa))(self.process_2fa)
        self.dp.message(StateFilter(ProxyStates.waiting_for_proxy))(self.proxy_manager.process_proxy_input)

    async def _cleanup_client(self, user_id: int):
        """Безопасно отключает и удаляет клиент из временного хранилища."""
        client = self.pending_clients.pop(user_id, None)
        if client and client.is_connected():
            try:
                await client.disconnect()
            except Exception:
                pass # Игнорируем ошибки при отключении

    async def send_new_message(self, user_id: int, state: FSMContext, send_func, *args, user_message: types.Message = None, **kwargs):
        """Отправка нового сообщения с удалением предыдущего"""
        data = await state.get_data()
        last_msg_id = data.get("last_msg_id")

        if last_msg_id:
            try:
                await self.bot.delete_message(chat_id=user_id, message_id=last_msg_id)
            except Exception:
                pass

        if user_message:
            try:
                await self.bot.delete_message(chat_id=user_id, message_id=user_message.message_id)
            except Exception:
                pass

        sent = await send_func(*args, **kwargs)
        await state.update_data(last_msg_id=sent.message_id)
        return sent

    async def get_all_accounts(self, user_id: int) -> List[UnifiedAccount]:
        """Получение всех аккаунтов пользователя из единой базы"""
        return await UnifiedAccountsDB.get_user_accounts(user_id)

    def get_accounts_keyboard(self, accounts: List[UnifiedAccount]) -> InlineKeyboardMarkup:
        """Клавиатура со списком аккаунтов"""
        keyboard = []

        for account in accounts:
            phone = account.phone
            icon = "📱"  # Единый аккаунт для всех ботов

            # Строка с аккаунтом и кнопкой удаления
            keyboard.append([
                InlineKeyboardButton(text=f"{icon} {phone}", callback_data=f"select_account_{phone}"),
                InlineKeyboardButton(text="🗑", callback_data=f"delete_unified_account_{account.id}")
            ])

        keyboard.append([InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="add_account")])
        keyboard.append([InlineKeyboardButton(text="🌐 Настройки прокси", callback_data="proxy_menu")])
        return InlineKeyboardMarkup(inline_keyboard=keyboard)

    def get_function_keyboard(self, phone: str) -> InlineKeyboardMarkup:
        """Клавиатура выбора функционала для аккаунта"""
        keyboard = [
            [InlineKeyboardButton(text="🚫 AutoBlacklist", callback_data=f"choose_function_blacklist_{phone}")],
            [InlineKeyboardButton(text="📨 AutoSender", callback_data=f"choose_function_sender_{phone}")],
            [InlineKeyboardButton(text="➕ AutoChatJoiner", callback_data=f"choose_function_chatjoiner_{phone}")],
            [InlineKeyboardButton(text="🤖 AutoAnswer", callback_data=f"choose_function_autoanswer_{phone}")],
            [InlineKeyboardButton(text="◀️ К списку аккаунтов", callback_data="back_to_accounts")]
        ]
        return InlineKeyboardMarkup(inline_keyboard=keyboard)

    async def show_accounts_menu(self, callback_or_message, state: FSMContext):
        """Показ главного меню с аккаунтами"""
        if isinstance(callback_or_message, types.CallbackQuery):
            user_id = callback_or_message.from_user.id
            send_func = callback_or_message.message.edit_text
        else:
            user_id = callback_or_message.from_user.id
            send_func = callback_or_message.answer

        await self._cleanup_client(user_id) # Принудительная очистка при выходе в главное меню

        accounts = await self.get_all_accounts(user_id)
        keyboard = self.get_accounts_keyboard(accounts)

        text = "🤖 <b>Multi-Bot Manager</b>\n\n"
        text += "📱 <b>Выберите аккаунт для работы:</b>\n\n"

        if accounts:
            text += f"<i>У вас {len(accounts)} аккаунт(ов)</i>\n"
            text += "Каждый аккаунт работает со всеми ботами\n\n"
        else:
            text += "<i>У вас пока нет добавленных аккаунтов.</i>\n"
            text += "Добавьте первый аккаунт для начала работы.\n\n"

        text += "👇 <b>Выберите аккаунт или добавьте новый:</b>"

        await send_func(text, reply_markup=keyboard, parse_mode="HTML")
        await state.clear()

    async def add_account_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Добавление нового аккаунта"""
        text = "📱 <b>Добавление аккаунта</b>\n\n"
        text += "Введите номер телефона в международном формате:\n"
        text += "<code>+79123456789</code>"

        await callback.message.edit_text(text, parse_mode="HTML")
        await state.set_state(UnifiedAccountStates.waiting_for_phone)
        await callback.answer()

    async def select_account_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Выбор аккаунта и показ функций"""
        phone = callback.data.split("_", 2)[2]  # select_account_+79123456789

        text = f"📱 <b>Аккаунт: {phone}</b>\n\n"
        text += "Выберите функционал для работы:\n\n"
        text += "🚫 <b>AutoBlacklist</b> - управление черным списком\n"
        text += "📨 <b>AutoSender</b> - авторассылка сообщений\n"
        text += "➕ <b>AutoChatJoiner</b> - автоматическое добавление в чаты\n"
        text += "🤖 <b>AutoAnswer</b> - автоответчик на новые сообщения"

        keyboard = self.get_function_keyboard(phone)
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        await callback.answer()

    async def choose_function_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Выбор функционала и переход к соответствующему боту"""
        parts = callback.data.split("_", 3)  # choose_function_blacklist_+79123456789
        function = parts[2]
        phone = parts[3]

        await state.update_data(selected_phone=phone)

        if function == "blacklist":
            # Переход к blacklist боту
            if not self.main_manager.blacklist_bot:
                from blacklist_bot_module import BlacklistBotManager
                self.main_manager.blacklist_bot = BlacklistBotManager(self.bot, self.dp, self.main_manager)

            await self.main_manager.blacklist_bot.start_with_account(callback, state, phone)

        elif function == "sender":
            # Переход к sender боту
            if not self.main_manager.sender_bot:
                from auto_sender_bot_module import AutoSenderBotManager
                self.main_manager.sender_bot = AutoSenderBotManager(self.bot, self.dp, self.main_manager)

            await self.main_manager.sender_bot.start_with_account(callback, state, phone)

        elif function == "chatjoiner":
            # Переход к chat joiner боту
            if not hasattr(self.main_manager, 'chatjoiner_bot') or not self.main_manager.chatjoiner_bot:
                from chat_joiner_bot_module import ChatJoinerBotManager
                self.main_manager.chatjoiner_bot = ChatJoinerBotManager(self.bot, self.dp, self.main_manager)

            await self.main_manager.chatjoiner_bot.start_chat_joiner_bot(callback, state)
            
        elif function == "autoanswer":
            if not hasattr(self.main_manager, 'answer_bot') or not self.main_manager.answer_bot:
                from auto_answer_bot_module import AutoAnswerBotManager
                self.main_manager.answer_bot = AutoAnswerBotManager(self.bot, self.dp, self.main_manager)

            await self.main_manager.answer_bot.start_with_account(callback, state, phone)

        await callback.answer()

    async def back_to_accounts_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Возврат к списку аккаунтов"""
        await self.show_accounts_menu(callback, state)

    # Методы добавления аккаунта
    async def process_phone(self, message: types.Message, state: FSMContext):
        phone = message.text.strip()

        # Проверяем формат номера
        if not phone.startswith('+'):
            await self.send_new_message(
                message.from_user.id, state, message.answer,
                "❌ <b>Неверный формат</b>\n\nНомер должен начинаться с '+'\nПример: +79123456789",
                user_message=message, parse_mode="HTML")
            return

        # Проверяем, нет ли уже такого номера
        existing_account = await UnifiedAccountsDB.get_account_by_phone(phone)
        if existing_account:
            await self.send_new_message(
                message.from_user.id, state, message.answer,
                f"❌ <b>Аккаунт уже существует</b>\n\nНомер {phone} уже добавлен в систему.",
                user_message=message, parse_mode="HTML")
            await self.show_accounts_menu(message, state) # Возврат в меню с очисткой
            return

        # Получаем прокси для текущего пользователя
        proxy = self.proxy_manager.get_telethon_proxy(message.from_user.id)

        await self._cleanup_client(message.from_user.id) # Очистка на случай, если предыдущая попытка зависла
        
        # Используем StringSession, которая хранится в памяти
        client = TelegramClient(StringSession(), TELETHON_API_ID, TELETHON_API_HASH, proxy=proxy)
        
        try:
            await client.connect()
            sent = await client.send_code_request(phone)
            
            self.pending_clients[message.from_user.id] = client
            await state.update_data(
                phone=phone,
                phone_code_hash=sent.phone_code_hash
            )

            await self.send_new_message(
                message.from_user.id, state, message.answer,
                f"📨 <b>Код отправлен</b>\n\nВведите код из Telegram для номера:\n<code>{phone}</code>",
                user_message=message, parse_mode="HTML")
            await state.set_state(UnifiedAccountStates.waiting_for_code)
        except Exception as e:
            await self._cleanup_client(message.from_user.id)
            error_text = str(e)
            if "A wait of" in error_text:
                # Извлекаем время ожидания
                import re
                match = re.search(r"A wait of (\\d+) seconds", error_text)
                if match:
                    seconds = int(match.group(1))
                    minutes = seconds // 60
                    await self.send_new_message(
                        message.from_user.id, state, message.answer,
                        f"⏰ <b>Ограничение Telegram</b>\n\nПодождите {minutes} минут перед следующей попыткой.",
                        user_message=message, parse_mode="HTML")
                else:
                    try:
                        wait_time = int(re.search(r'\\d+', error_text).group())
                        error_msg = f"⏳ <b>Слишком много попыток</b>\n\nПожалуйста, подождите {wait_time} секунд."
                    except (ValueError, AttributeError):
                        error_msg = f"🚫 <b>Произошла ошибка:</b>\n\n<code>{escape(error_text)}</code>"
            else:
                error_msg = f"🚫 <b>Произошла ошибка:</b>\n\n<code>{escape(error_text)}</code>"
            
            await self.send_new_message(
                message.from_user.id, state, message.answer, error_msg,
                user_message=message, parse_mode="HTML")
            await state.clear()

    async def process_code(self, message: types.Message, state: FSMContext):
        code = message.text.strip()
        data = await state.get_data()
        phone = data.get('phone')
        phone_code_hash = data.get('phone_code_hash')

        client = self.pending_clients.get(message.from_user.id)

        if not client or not phone or not phone_code_hash:
            await self.send_new_message(
                message.from_user.id, state, message.answer,
                "🚫 <b>Сессия истекла.</b>\n\nПожалуйста, начните добавление аккаунта заново.",
                user_message=message, parse_mode="HTML"
            )
            await self.show_accounts_menu(message, state)
            return

        try:
            await client.sign_in(phone, code, phone_code_hash=phone_code_hash)
            
            # Теперь сессия строковая и ее можно сохранить напрямую
            new_session_str = client.session.save()
            logging.info(f"Сохранение сессии для {phone}: {new_session_str[:25]}...") # Логируем начало сессии
            me = await client.get_me()
            
            await UnifiedAccountsDB.add_account(
                user_id=message.from_user.id,
                phone=phone,
                session_string=new_session_str,
                telegram_id=me.id,
                username=me.username
            )

            await self.send_new_message(
                message.from_user.id, state, message.answer,
                f"✅ <b>Аккаунт {phone} успешно добавлен!</b>",
                user_message=message, parse_mode="HTML")
            await self._cleanup_client(message.from_user.id)
            await state.clear()
            # Показываем обновленное меню
            await self.show_accounts_menu(message, state)

        except SessionPasswordNeededError:
            await self.send_new_message(
                message.from_user.id, state, message.answer,
                "🔐 <b>Требуется 2FA пароль</b>\n\nВведите пароль двухфакторной аутентификации:",
                user_message=message, parse_mode="HTML")
            await state.set_state(UnifiedAccountStates.waiting_for_2fa)
        
        except Exception as e:
            await self.send_new_message(
                message.from_user.id, state, message.answer,
                f"🚫 <b>Ошибка:</b> <code>{escape(str(e))}</code>\n\nПопробуйте снова, начав с ввода номера.",
                user_message=message, parse_mode="HTML")
            await self._cleanup_client(message.from_user.id)
            await self.show_accounts_menu(message, state)

    async def process_2fa(self, message: types.Message, state: FSMContext):
        """Обработка пароля двухфакторной аутентификации"""
        password = message.text.strip()
        data = await state.get_data()
        phone = data.get('phone')

        client = self.pending_clients.get(message.from_user.id)
        
        if not client or not phone:
            await self.send_new_message(
                message.from_user.id, state, message.answer,
                "🚫 <b>Сессия истекла.</b>\n\nПожалуйста, начните добавление аккаунта заново.",
                user_message=message, parse_mode="HTML"
            )
            await self.show_accounts_menu(message, state)
            return

        try:
            await client.sign_in(password=password)
            
            # Сессия строковая и ее можно сохранить напрямую
            new_session_str = client.session.save()
            logging.info(f"Сохранение сессии (2FA) для {phone}: {new_session_str[:25]}...") # Логируем начало сессии
            me = await client.get_me()
            
            await UnifiedAccountsDB.add_account(
                user_id=message.from_user.id,
                phone=phone,
                session_string=new_session_str,
                telegram_id=me.id,
                username=me.username
            )

            await self.send_new_message(
                message.from_user.id, state, message.answer,
                f"✅ <b>Аккаунт {phone} успешно добавлен!</b>",
                user_message=message, parse_mode="HTML")
            await self._cleanup_client(message.from_user.id)
            await state.clear()
            # Показываем обновленное меню
            await self.show_accounts_menu(message, state)

        except Exception as e:
            await self.send_new_message(
                message.from_user.id, state, message.answer,
                f"🚫 <b>Ошибка:</b> <code>{escape(str(e))}</code>\n\nПопробуйте снова, начав с ввода номера.",
                user_message=message, parse_mode="HTML")
            await self._cleanup_client(message.from_user.id)
            await self.show_accounts_menu(message, state)

    async def delete_account_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Подтверждение удаления аккаунта"""
        account_id = int(callback.data.split("_")[3])  # delete_unified_account_123
        account = await UnifiedAccountsDB.get_account_by_id(account_id)

        if not account:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nАккаунт не найден.", parse_mode="HTML")
            await callback.answer()
            return

        text = f"🗑 <b>Удаление аккаунта</b>\n\n"
        text += f"📱 <b>Номер:</b> {account.phone}\n"
        text += f"👤 <b>Username:</b> {account.username or 'Не указан'}\n\n"
        text += "⚠️ <b>Внимание!</b> Это действие нельзя отменить.\n"
        text += "Аккаунт будет полностью удален из всех ботов."

        keyboard = [
            [InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"confirm_delete_unified_{account_id}")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="back_to_accounts")]
        ]

        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard), parse_mode="HTML")
        await callback.answer()

    async def confirm_delete_account_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Реальное удаление аккаунта"""
        account_id = int(callback.data.split("_")[3])  # confirm_delete_unified_123
        account = await UnifiedAccountsDB.get_account_by_id(account_id)

        if not account:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nАккаунт не найден.", parse_mode="HTML")
            await callback.answer()
            return

        # Завершаем сессию Telegram если она активна
        if account.session_string:
            try:
                client = TelegramClient(StringSession(account.session_string), TELETHON_API_ID, TELETHON_API_HASH)
                await client.connect()

                # Завершаем сессию
                await client.log_out()
                await client.disconnect()
            except Exception as e:
                # Игнорируем ошибки завершения сессии, главное - удалить из базы
                pass

        # Удаляем аккаунт из единой базы данных
        success = await UnifiedAccountsDB.delete_account(account_id)

        if success:
            text = f"✅ <b>Аккаунт удален</b>\n\n"
            text += f"📱 Номер {account.phone} успешно удален из системы.\n"
            text += "Сессия завершена, можно добавить номер заново."

            keyboard = [[InlineKeyboardButton(text="◀️ К списку аккаунтов", callback_data="back_to_accounts")]]

            await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard), parse_mode="HTML")
        else:
            text = "❌ <b>Ошибка удаления</b>\n\nНе удалось удалить аккаунт из базы данных."
            keyboard = [[InlineKeyboardButton(text="◀️ К списку аккаунтов", callback_data="back_to_accounts")]]
            await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard), parse_mode="HTML")

        await callback.answer()