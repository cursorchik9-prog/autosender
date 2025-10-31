import asyncio
import logging
from typing import Optional
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

# Импортируем все модули из основного blacklist бота
from blacklist import BlacklistManager
from proxy_manager import ProxyManager
from account_manager import AccountManager
from utils import parse_user_input, AntiDetection

class BlacklistStates(StatesGroup):
    waiting_for_user = State()
    waiting_for_user_list = State()
    waiting_for_phone = State()
    waiting_for_code = State()
    waiting_for_2fa = State()

class ProxyStates(StatesGroup):
    waiting_for_url = State()
    waiting_for_username = State()
    waiting_for_password = State()

class BlacklistBotManager:
    def __init__(self, bot: Bot, dp: Dispatcher, main_manager):
        self.bot = bot
        self.dp = dp
        self.main_manager = main_manager

        # Инициализация компонентов
        self.blacklist = BlacklistManager()
        self.proxy_manager = ProxyManager()
        self.anti_detection = AntiDetection()
        self.account_manager = AccountManager()
        self.telegram_clients = {}

        # Регистрируем обработчики
        self.register_handlers()

    def register_handlers(self):
        """Регистрация обработчиков для blacklist бота"""
        # Основные обработчики
        self.dp.callback_query(F.data == "bl_add_user")(self.add_user_callback)
        self.dp.callback_query(F.data == "bl_add_user_list")(self.add_user_list_callback)
        self.dp.callback_query(F.data == "bl_remove_user")(self.remove_user_callback)
        self.dp.callback_query(F.data == "bl_list_users")(self.list_users_callback)
        self.dp.callback_query(F.data == "back_to_main")(self.back_to_main_callback)

        # Обработчики для разблокировки и навигации
        self.dp.callback_query(F.data.startswith("unblock_"))(self.unblock_user_callback)
        self.dp.callback_query(F.data.startswith("unblock_page_"))(self.unblock_page_callback)
        self.dp.callback_query(F.data.startswith("blocked_page_"))(self.blocked_page_callback)

        # Обработчики состояний
        self.dp.message(StateFilter(BlacklistStates.waiting_for_user))(self.process_user_input)
        self.dp.message(StateFilter(BlacklistStates.waiting_for_user_list))(self.process_user_list)
        self.dp.message(StateFilter(BlacklistStates.waiting_for_phone))(self.account_phone_handler)
        self.dp.message(StateFilter(BlacklistStates.waiting_for_code))(self.account_code_handler)
        self.dp.message(StateFilter(BlacklistStates.waiting_for_2fa))(self.account_2fa_handler)

    def get_blacklist_keyboard(self) -> InlineKeyboardMarkup:
        """Главная клавиатура blacklist бота"""
        keyboard = [
            [InlineKeyboardButton(text="🚫 Заблокировать", callback_data="bl_add_user")],
            [InlineKeyboardButton(text="📝 Заблокировать список", callback_data="bl_add_user_list")],
            [InlineKeyboardButton(text="🔓 Разблокировать", callback_data="bl_remove_user")],
            [InlineKeyboardButton(text="📋 Заблокированные", callback_data="bl_list_users")],
            [InlineKeyboardButton(text="◀️ К списку аккаунтов", callback_data="back_to_accounts")]
        ]
        return InlineKeyboardMarkup(inline_keyboard=keyboard)

    async def start_blacklist_bot(self, callback: types.CallbackQuery, state: FSMContext):
        """Запуск blacklist бота (старый метод)"""
        await self.show_account_selection(callback, state)

    async def start_with_account(self, callback: types.CallbackQuery, state: FSMContext, phone: str):
        """Запуск blacklist бота с конкретным аккаунтом"""
        from unified_accounts import UnifiedAccountsDB

        # Получаем аккаунт из единой базы
        account = await UnifiedAccountsDB.get_account_by_phone(phone)

        if not account:
            text = f"❌ <b>Аккаунт {phone} не найден</b>\n\n"
            text += "Аккаунт не найден в системе."

            keyboard = [[InlineKeyboardButton(text="◀️ К списку аккаунтов", callback_data="back_to_accounts")]]
            await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))
            await callback.answer()
            return

        # Сохраняем выбранный аккаунт в состоянии
        await state.update_data(selected_phone=phone, selected_account_id=account.id)

        # Показываем главное меню blacklist бота
        text = f"🚫 <b>AutoBlacklist - {phone}</b>\n\n"
        text += "Управление черным списком Telegram\n\n"
        text += "<b>Доступные функции:</b>\n"
        text += "🚫 Заблокировать пользователя\n"
        text += "📝 Заблокировать список пользователей\n"
        text += "🔓 Разблокировать пользователя\n"
        text += "📋 Просмотр заблокированных\n"
        text += "🌐 Настройки прокси\n\n"
        text += "👇 <b>Выберите действие:</b>"

        keyboard = self.get_blacklist_keyboard()
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        await callback.answer()

    async def show_account_selection(self, callback: types.CallbackQuery, state: FSMContext):
        """Показ выбора аккаунта для blacklist бота"""
        user_id = callback.from_user.id
        accounts = await self.account_manager.get_user_accounts(user_id)

        if not accounts:
            text = "🚫 <b>AutoBlacklist Bot</b>\n\n"
            text += "Для работы с ботом нужно добавить ваш Telegram аккаунт.\n"
            text += "Нажмите кнопку ниже для добавления первого аккаунта."

            keyboard = [
                [InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="bl_add_account")],
                [InlineKeyboardButton(text="◀️ К выбору ботов", callback_data="back_to_bot_selection")]
            ]
            await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))
        else:
            text = "🚫 <b>AutoBlacklist Bot</b>\n\n"
            text += "📱 <b>Выберите аккаунт для работы:</b>\n\n"
            keyboard = []

            for account in accounts:
                phone = account['phone']
                is_active = account.get('is_active', False)

                button_text = f"{'✅' if is_active else '📱'} {phone}"
                if is_active:
                    button_text += " (активный)"

                keyboard.append([InlineKeyboardButton(
                    text=button_text,
                    callback_data=f"bl_select_account_{phone}"
                )])

            keyboard.append([InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="bl_add_account")])
            keyboard.append([InlineKeyboardButton(text="◀️ К выбору ботов", callback_data="back_to_bot_selection")])

            await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))

    # Удален старый метод get_user_client, используем get_user_client_from_unified

    async def delete_and_send(self, message_or_callback, text: str, keyboard):
        """Удаление предыдущего сообщения и отправка нового"""
        if isinstance(message_or_callback, types.CallbackQuery):
            return await message_or_callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        else:
            try:
                await message_or_callback.delete()
            except:
                pass
            return await message_or_callback.answer(text, reply_markup=keyboard, parse_mode="HTML")

    def get_back_keyboard(self) -> InlineKeyboardMarkup:
        """Клавиатура с кнопкой назад"""
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_main")]
        ])

    async def get_user_client_from_unified(self, user_id: int, phone: str) -> Optional[object]:
        """Получает Telethon клиент для аккаунта из единой базы"""
        try:
            from unified_accounts import UnifiedAccountsDB
            from telethon import TelegramClient as TelethonClient
            from telethon.sessions import StringSession
            import config

            account = await UnifiedAccountsDB.get_account_by_phone(phone)

            if not account or not account.session_string:
                logging.error(f"No account or session for {phone}")
                return None

            # Создаем Telethon клиент напрямую
            telethon_client = TelethonClient(
                StringSession(account.session_string),
                config.TELETHON_API_ID,
                config.TELETHON_API_HASH
            )

            logging.info(f"Created Telethon client for {phone}")
            return telethon_client

        except Exception as e:
            logging.error(f"Error getting unified client for {phone}: {e}")
            return None

    # Основные функции блокировки
    async def add_user_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Блокировка одного пользователя"""
        # Проверяем, что аккаунт выбран
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nНе выбран аккаунт. Вернитесь к выбору аккаунта.", reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
            await callback.answer()
            return

        # Сохраняем аккаунт в состоянии
        await state.update_data(selected_phone=phone)

        text = "🚫 <b>Блокировка пользователя</b>\n\nОтправьте @username или ID пользователя:"
        await callback.message.edit_text(text, reply_markup=self.get_back_keyboard(), parse_mode="HTML")
        await state.set_state(BlacklistStates.waiting_for_user)
        await callback.answer()

    async def add_user_list_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Блокировка списка пользователей"""
        # Проверяем, что аккаунт выбран
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nНе выбран аккаунт. Вернитесь к выбору аккаунта.", reply_markup=self.get_blacklist_keyboard())
            await callback.answer()
            return

        # Сохраняем аккаунт в состоянии
        await state.update_data(selected_phone=phone)

        text = "📝 <b>Блокировка списка пользователей</b>\n\n"
        text += "Отправьте список пользователей (каждый с новой строки):\n"
        text += "• @username\n"
        text += "• 123456789\n"
        text += "• @another_user\n\n"
        text += "Пример:\n"
        text += "@user1\n123456789\n@user2"

        await callback.message.edit_text(text, reply_markup=self.get_back_keyboard(), parse_mode="HTML")
        await state.set_state(BlacklistStates.waiting_for_user_list)
        await callback.answer()

    async def remove_user_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Разблокировка пользователей"""
        await self.show_unblock_users_page(callback, 1)

    async def list_users_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Просмотр заблокированных пользователей"""
        await self.show_blocked_users_page(callback, 1)

    # Реализация разблокировки и просмотра заблокированных
    async def show_unblock_users_page(self, callback: types.CallbackQuery, page: int):
        """Показ страницы с заблокированными пользователями для разблокировки"""
        # Получаем состояние через диспетчер
        from aiogram.fsm.context import FSMContext
        from aiogram.fsm.storage.base import StorageKey

        state = FSMContext(
            storage=self.dp.storage,
            key=StorageKey(
                bot_id=callback.bot.id,
                chat_id=callback.from_user.id,
                user_id=callback.from_user.id
            )
        )
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nНе выбран аккаунт.", reply_markup=self.get_blacklist_keyboard())
            await callback.answer()
            return

        # Получаем клиент для выбранного аккаунта
        client = await self.get_user_client_from_unified(callback.from_user.id, phone)
        if not client:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nНе удалось подключиться к аккаунту.", reply_markup=self.get_blacklist_keyboard())
            await callback.answer()
            return

        # Получаем заблокированных пользователей из Telegram через Telethon
        text = "🔍 <b>Загрузка заблокированных...</b>"
        await callback.message.edit_text(text)

        blocked_users = []
        try:
            await client.connect()

            # Получаем заблокированных через Telethon
            from telethon.tl.functions.contacts import GetBlockedRequest
            result = await client(GetBlockedRequest(offset=0, limit=100))

            for user in result.users:
                blocked_users.append({
                    "id": user.id,
                    "username": getattr(user, 'username', None),
                    "first_name": getattr(user, 'first_name', ''),
                    "last_name": getattr(user, 'last_name', ''),
                    "is_bot": getattr(user, 'bot', False)
                })

            await client.disconnect()

        except Exception as e:
            logging.error(f"Error getting blocked users from Telegram: {e}")
            try:
                await client.disconnect()
            except:
                pass

            # Если не удалось получить из Telegram, используем локальный список
            local_users = await self.blacklist.get_all_users()
            if local_users:
                blocked_users = [
                    {
                        "id": user["id"],
                        "username": user.get("username"),
                        "first_name": user.get("username", "").replace("@", "") if user.get("username") else "",
                        "last_name": "",
                        "is_bot": False
                    }
                    for user in local_users
                ]

        if not blocked_users:
            text = "🔓 <b>Разблокировка</b>\n\nНет заблокированных пользователей."
            await callback.message.edit_text(text, reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
            await callback.answer()
            return

        # Пагинация
        per_page = 5
        total_pages = (len(blocked_users) + per_page - 1) // per_page
        start_idx = (page - 1) * per_page
        end_idx = start_idx + per_page
        page_users = blocked_users[start_idx:end_idx]

        text = f"🔓 <b>Разблокировка пользователей</b>\n\n"
        text += f"Страница {page}/{total_pages} (всего: {len(blocked_users)})\n\n"

        keyboard = []
        for user in page_users:
            user_display = f"ID: {user['id']}"
            if user.get('username'):
                user_display = f"@{user['username']}"
            elif user.get('first_name'):
                user_display = user['first_name']

            keyboard.append([InlineKeyboardButton(
                text=f"🔓 {user_display}",
                callback_data=f"unblock_{user['id']}"
            )])

        # Навигация
        nav_buttons = []
        if page > 1:
            nav_buttons.append(InlineKeyboardButton(text="◀️", callback_data=f"unblock_page_{page-1}"))
        if page < total_pages:
            nav_buttons.append(InlineKeyboardButton(text="▶️", callback_data=f"unblock_page_{page+1}"))

        if nav_buttons:
            keyboard.append(nav_buttons)

        keyboard.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_main")])

        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard), parse_mode="HTML")
        await callback.answer()

    async def show_blocked_users_page(self, callback: types.CallbackQuery, page: int):
        """Показ страницы с заблокированными пользователями для просмотра"""
        # Получаем состояние через диспетчер
        from aiogram.fsm.context import FSMContext
        from aiogram.fsm.storage.base import StorageKey

        state = FSMContext(
            storage=self.dp.storage,
            key=StorageKey(
                bot_id=callback.bot.id,
                chat_id=callback.from_user.id,
                user_id=callback.from_user.id
            )
        )
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nНе выбран аккаунт.", reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
            await callback.answer()
            return

        # Получаем клиент для выбранного аккаунта
        client = await self.get_user_client_from_unified(callback.from_user.id, phone)
        if not client:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nНе удалось подключиться к аккаунту.", reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
            await callback.answer()
            return

        # Получаем заблокированных пользователей из Telegram через Telethon
        text = "🔍 <b>Загрузка списка...</b>"
        await callback.message.edit_text(text, parse_mode="HTML")

        blocked_users = []
        try:
            await client.connect()

            # Получаем заблокированных через Telethon
            from telethon.tl.functions.contacts import GetBlockedRequest
            result = await client(GetBlockedRequest(offset=0, limit=100))

            for user in result.users:
                blocked_users.append({
                    "id": user.id,
                    "username": getattr(user, 'username', None),
                    "first_name": getattr(user, 'first_name', ''),
                    "last_name": getattr(user, 'last_name', ''),
                    "is_bot": getattr(user, 'bot', False)
                })

            await client.disconnect()

        except Exception as e:
            logging.error(f"Error getting blocked users from Telegram: {e}")
            try:
                await client.disconnect()
            except:
                pass

            # Если не удалось получить из Telegram, используем локальный список
            local_users = await self.blacklist.get_all_users()
            if local_users:
                blocked_users = [
                    {
                        "id": user["id"],
                        "username": user.get("username"),
                        "first_name": user.get("username", "").replace("@", "") if user.get("username") else "",
                        "last_name": "",
                        "is_bot": False
                    }
                    for user in local_users
                ]

        if not blocked_users:
            text = "📋 <b>Черный список пуст</b>\n\nНет заблокированных пользователей."
            await callback.message.edit_text(text, reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
            await callback.answer()
            return

        # Пагинация
        per_page = 10
        total_pages = (len(blocked_users) + per_page - 1) // per_page
        start_idx = (page - 1) * per_page
        end_idx = start_idx + per_page
        page_users = blocked_users[start_idx:end_idx]

        text = f"📋 <b>Заблокированные пользователи</b>\n\n"
        text += f"Страница {page}/{total_pages} (всего: {len(blocked_users)})\n\n"

        for i, user in enumerate(page_users, start_idx + 1):
            user_display = f"ID: {user['id']}"
            if user.get('username'):
                user_display = f"@{user['username']}"
            elif user.get('first_name'):
                user_display = user['first_name']

            text += f"{i}. {user_display}\n"

        # Навигация
        keyboard = []
        nav_buttons = []
        if page > 1:
            nav_buttons.append(InlineKeyboardButton(text="◀️", callback_data=f"blocked_page_{page-1}"))
        if page < total_pages:
            nav_buttons.append(InlineKeyboardButton(text="▶️", callback_data=f"blocked_page_{page+1}"))

        if nav_buttons:
            keyboard.append(nav_buttons)

        keyboard.append([InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_main")])

        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard), parse_mode="HTML")
        await callback.answer()

    # Обработчики для разблокировки и навигации
    async def unblock_user_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Разблокировка конкретного пользователя"""
        user_id = int(callback.data.split("_")[1])
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nНе выбран аккаунт.", reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
            await callback.answer()
            return

        # Получаем клиент для выбранного аккаунта
        client = await self.get_user_client_from_unified(callback.from_user.id, phone)
        if not client:
            await callback.message.edit_text("❌ <b>Ошибка</b>\n\nНе удалось подключиться к аккаунту.", reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
            await callback.answer()
            return

        # Разблокируем пользователя в Telegram через Telethon
        text = "⚡ <b>Разблокировка пользователя...</b>"
        await callback.message.edit_text(text, parse_mode="HTML")

        try:
            await client.connect()

            # Сначала получаем список заблокированных, чтобы найти правильный InputUser
            from telethon.tl.functions.contacts import GetBlockedRequest, UnblockRequest

            try:
                # Получаем список заблокированных пользователей
                result = await client(GetBlockedRequest(offset=0, limit=200))

                # Ищем нужного пользователя в списке заблокированных
                target_user = None
                for user in result.users:
                    if user.id == user_id:
                        target_user = user
                        break

                if target_user:
                    # Используем найденного пользователя для разблокировки (у него есть правильный access_hash)
                    await client(UnblockRequest(id=target_user))

                    await client.disconnect()

                    # Удаляем из локального списка
                    await self.blacklist.remove_user(user_id)

                    user_display = f"ID: {user_id}"
                    if hasattr(target_user, 'username') and target_user.username:
                        user_display = f"@{target_user.username} ({user_display})"
                    elif hasattr(target_user, 'first_name') and target_user.first_name:
                        user_display = f"{target_user.first_name} ({user_display})"

                    text = f"✅ <b>Пользователь разблокирован в Telegram</b>\n\n👤 {user_display}"
                    logging.info(f"Successfully unblocked user {user_id} from blocked list")

                else:
                    # Пользователь не найден в списке заблокированных
                    await client.disconnect()

                    # Возможно, он уже разблокирован в Telegram, просто удаляем из локального списка
                    await self.blacklist.remove_user(user_id)

                    text = f"ℹ️ <b>Пользователь не найден в заблокированных</b>\n\n👤 ID: {user_id}\n\n<i>Возможно, уже разблокирован в Telegram. Удален из локального списка.</i>"
                    logging.info(f"User {user_id} not found in blocked list, removed from local only")

            except Exception as blocked_error:
                logging.error(f"Error getting blocked list: {blocked_error}")

                # Fallback: пытаемся разблокировать напрямую по ID
                try:
                    user_entity = await client.get_entity(user_id)
                    await client(UnblockRequest(id=user_entity))

                    await client.disconnect()
                    await self.blacklist.remove_user(user_id)

                    text = f"✅ <b>Пользователь разблокирован</b>\n\n👤 ID: {user_id}"
                    logging.info(f"Successfully unblocked user {user_id} via get_entity")

                except Exception as entity_error:
                    logging.error(f"Failed to unblock user {user_id} via entity: {entity_error}")
                    await client.disconnect()

                    # Последний fallback - удаляем только из локального списка
                    await self.blacklist.remove_user(user_id)

                    text = f"⚠️ <b>Не удалось разблокировать в Telegram</b>\n\n👤 ID: {user_id}\n\n<i>Пользователь удален из локального списка, но может остаться заблокированным в Telegram. Попробуйте разблокировать вручную в приложении Telegram.</i>"
                    logging.info(f"Could not unblock user {user_id} in Telegram, removed from local only")

        except Exception as e:
            logging.error(f"Error unblocking user {user_id}: {e}")
            try:
                await client.disconnect()
            except:
                pass
            text = f"❌ <b>Ошибка разблокировки</b>\n\n{str(e)}"

        await callback.message.edit_text(text, reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
        await callback.answer()

    async def unblock_page_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Навигация по страницам разблокировки"""
        page = int(callback.data.split("_")[2])  # unblock_page_2
        await self.show_unblock_users_page(callback, page)

    async def blocked_page_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Навигация по страницам просмотра заблокированных"""
        page = int(callback.data.split("_")[2])  # blocked_page_2
        await self.show_blocked_users_page(callback, page)

    async def back_to_main_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Возврат к главному меню blacklist бота"""
        data = await state.get_data()
        phone = data.get('selected_phone')

        if phone:
            # Убеждаемся, что аккаунт сохранен в состоянии
            await state.update_data(selected_phone=phone)

            # Показываем главное меню blacklist бота
            text = f"🚫 <b>AutoBlacklist - {phone}</b>\n\n"
            text += "Управление черным списком Telegram\n\n"
            text += "<b>Доступные функции:</b>\n"
            text += "🚫 Заблокировать пользователя\n"
            text += "📝 Заблокировать список пользователей\n"
            text += "🔓 Разблокировать пользователя\n"
            text += "📋 Просмотр заблокированных\n\n"
            text += "👇 <b>Выберите действие:</b>"

            keyboard = self.get_blacklist_keyboard()
            await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        else:
            # Если нет выбранного аккаунта, возвращаемся к списку аккаунтов
            await self.main_manager.account_manager.show_accounts_menu(callback, state)

        # НЕ очищаем состояние, чтобы сохранить selected_phone
        await callback.answer()

    # Обработчики состояний для блокировки
    async def process_user_input(self, message: types.Message, state: FSMContext):
        """Обработка ввода одного пользователя для блокировки"""
        user_input = message.text.strip()
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await self.delete_and_send(message, "❌ <b>Ошибка</b>\n\nНе выбран аккаунт.", self.get_back_keyboard())
            return

        # Получаем клиент для выбранного аккаунта
        client = await self.get_user_client_from_unified(message.from_user.id, phone)
        if not client:
            await self.delete_and_send(message, "❌ <b>Ошибка</b>\n\nНе удалось подключиться к аккаунту.", self.get_back_keyboard())
            return

        # Парсим ввод пользователя
        username, user_id = parse_user_input(user_input)

        # Если username, получаем ID
        if username and not user_id:
            text = "🔍 <b>Поиск пользователя...</b>"
            search_msg = await self.delete_and_send(message, text, None)

            try:
                await client.connect()

                # Ищем пользователя через Telethon
                try:
                    user_entity = await client.get_entity(username)
                    user_id = user_entity.id
                    username = getattr(user_entity, 'username', username)
                    logging.info(f"Found user {username} with ID {user_id}")
                except Exception as e:
                    logging.error(f"User {username} not found: {e}")
                    await client.disconnect()
                    await search_msg.edit_text("❌ <b>Пользователь не найден</b>\n\nПроверьте правильность @username.", reply_markup=self.get_back_keyboard(), parse_mode="HTML")
                    return

                await client.disconnect()

            except Exception as e:
                logging.error(f"Error connecting to search user: {e}")
                await search_msg.edit_text("❌ <b>Ошибка подключения</b>\n\nНе удалось подключиться к Telegram.", reply_markup=self.get_back_keyboard(), parse_mode="HTML")
                return

        if not user_id:
            await self.delete_and_send(message, "❌ <b>Неверный формат</b>\n\nИспользуйте @username или ID пользователя.", self.get_back_keyboard())
            return

        # Блокируем пользователя в Telegram через Telethon
        text = "⚡ <b>Блокировка пользователя...</b>"
        block_msg = await self.delete_and_send(message, text, None)

        try:
            await client.connect()

            # Блокируем пользователя через Telethon
            from telethon.tl.functions.contacts import BlockRequest
            await client(BlockRequest(id=user_id))

            await client.disconnect()

            # Также сохраняем в локальный список для истории
            await self.blacklist.add_user(user_id, username, "Заблокирован через бота")

            user_display = f"ID: {user_id}"
            if username:
                user_display = f"@{username} ({user_display})"

            text = f"✅ <b>Пользователь заблокирован</b>\n\n👤 {user_display}"
            logging.info(f"Successfully blocked user {user_id}")

        except Exception as e:
            logging.error(f"Error blocking user {user_id}: {e}")
            try:
                await client.disconnect()
            except:
                pass
            text = f"❌ <b>Ошибка блокировки</b>\n\n{str(e)}"

        await block_msg.edit_text(text, reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
        # НЕ очищаем состояние, чтобы сохранить selected_phone

    async def process_user_list(self, message: types.Message, state: FSMContext):
        """Обработка списка пользователей для блокировки"""
        user_list = message.text.strip()
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await self.delete_and_send(message, "❌ <b>Ошибка</b>\n\nНе выбран аккаунт.", self.get_back_keyboard())
            return

        # Получаем клиент для выбранного аккаунта
        client = await self.get_user_client_from_unified(message.from_user.id, phone)
        if not client:
            await self.delete_and_send(message, "❌ <b>Ошибка</b>\n\nНе удалось подключиться к аккаунту.", self.get_back_keyboard())
            return

        # Разбиваем список на строки
        user_lines = [line.strip() for line in user_list.split('\n') if line.strip()]

        if not user_lines:
            await self.delete_and_send(message, "❌ <b>Пустой список</b>\n\nВведите хотя бы одного пользователя.", self.get_back_keyboard())
            return

        # Показываем прогресс
        text = f"⚡ <b>Блокировка пользователей...</b>\n\nВсего: {len(user_lines)}\nПрогресс: 0/{len(user_lines)}"
        status_msg = await self.delete_and_send(message, text, None)

        blocked_count = 0
        failed_count = 0
        results = []

        for i, user_input in enumerate(user_lines, 1):
            username, user_id = parse_user_input(user_input)

            # Обновляем статус
            progress_text = f"⚡ <b>Блокировка пользователей...</b>\n\n"
            progress_text += f"Прогресс: {i}/{len(user_lines)}\n"
            progress_text += f"Текущий: {user_input}"

            try:
                await status_msg.edit_text(progress_text, parse_mode="HTML")
            except:
                pass

            # Если username, получаем ID
            if username and not user_id:
                try:
                    await client.connect()
                    user_entity = await client.get_entity(username)
                    user_id = user_entity.id
                    username = getattr(user_entity, 'username', username)
                    await client.disconnect()
                except Exception as e:
                    logging.error(f"User {username} not found: {e}")
                    try:
                        await client.disconnect()
                    except:
                        pass
                    results.append(f"❌ {user_input} - не найден")
                    failed_count += 1
                    continue

            # Блокируем пользователя через Telethon
            if user_id:
                try:
                    await client.connect()
                    from telethon.tl.functions.contacts import BlockRequest
                    await client(BlockRequest(id=user_id))
                    await client.disconnect()

                    await self.blacklist.add_user(user_id, username, "Заблокирован списком")
                    results.append(f"✅ {user_input}")
                    blocked_count += 1
                    logging.info(f"Successfully blocked user {user_id} from list")

                except Exception as e:
                    logging.error(f"Error blocking user {user_id}: {e}")
                    try:
                        await client.disconnect()
                    except:
                        pass
                    results.append(f"❌ {user_input} - ошибка блокировки")
                    failed_count += 1
            else:
                results.append(f"❌ {user_input} - неверный формат")
                failed_count += 1

        # Показываем результат
        result_text = f"📊 <b>Результат блокировки</b>\n\n"
        result_text += f"✅ Заблокировано: {blocked_count}\n"
        result_text += f"❌ Ошибок: {failed_count}\n\n"

        if len(results) <= 10:
            result_text += "Детали:\n" + "\n".join(results)
        else:
            result_text += "Детали (первые 10):\n" + "\n".join(results[:10])
            result_text += f"\n... и еще {len(results) - 10}"

        await status_msg.edit_text(result_text, reply_markup=self.get_blacklist_keyboard(), parse_mode="HTML")
        # НЕ очищаем состояние, чтобы сохранить selected_phone

    # Заглушки для остальных обработчиков
    async def account_phone_handler(self, message: types.Message, state: FSMContext):
        await message.answer("Обработка телефона...", parse_mode="HTML")
        await state.clear()

    async def account_code_handler(self, message: types.Message, state: FSMContext):
        await message.answer("Обработка кода...", parse_mode="HTML")
        await state.clear()

    async def account_2fa_handler(self, message: types.Message, state: FSMContext):
        await message.answer("Обработка 2FA...", parse_mode="HTML")
        await state.clear()
