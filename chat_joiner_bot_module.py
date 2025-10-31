import asyncio
import logging
import re
from typing import Optional
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

class ChatJoinerStates(StatesGroup):
    waiting_for_chat = State()
    waiting_for_chat_list = State()

class ChatJoinerBotManager:
    def __init__(self, bot: Bot, dp: Dispatcher, main_manager=None):
        self.bot = bot
        self.dp = dp
        self.main_manager = main_manager
        self.register_handlers()

    def register_handlers(self):
        """Регистрация обработчиков для chat joiner бота"""
        # Основные обработчики
        self.dp.callback_query(F.data == "cj_add_chat")(self.add_chat_callback)
        self.dp.callback_query(F.data == "cj_add_chat_list")(self.add_chat_list_callback)
        self.dp.callback_query(F.data == "back_to_chat_joiner")(self.back_to_main_callback)

        # Обработчики состояний
        self.dp.message(StateFilter(ChatJoinerStates.waiting_for_chat))(self.process_chat_input)
        self.dp.message(StateFilter(ChatJoinerStates.waiting_for_chat_list))(self.process_chat_list)

    def get_chat_joiner_keyboard(self) -> InlineKeyboardMarkup:
        """Главная клавиатура chat joiner бота"""
        keyboard = [
            [InlineKeyboardButton(text="➕ Добавить чат", callback_data="cj_add_chat")],
            [InlineKeyboardButton(text="📝 Добавить список чатов", callback_data="cj_add_chat_list")],
            [InlineKeyboardButton(text="◀️ К списку аккаунтов", callback_data="back_to_accounts")]
        ]
        return InlineKeyboardMarkup(inline_keyboard=keyboard)

    def get_back_keyboard(self) -> InlineKeyboardMarkup:
        """Клавиатура с кнопкой назад"""
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="back_to_chat_joiner")]
        ])

    async def start_chat_joiner_bot(self, callback: types.CallbackQuery, state: FSMContext):
        """Запуск chat joiner бота"""
        # Получаем данные о выбранном аккаунте
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await callback.message.edit_text(
                "❌ <b>Ошибка</b>\n\nНе выбран аккаунт.",
                reply_markup=self.get_chat_joiner_keyboard(),
                parse_mode="HTML"
            )
            await callback.answer()
            return

        # Сохраняем аккаунт в состоянии для дальнейшего использования
        await state.update_data(selected_phone=phone)

        # Показываем главное меню chat joiner бота
        text = f"➕ <b>AutoChatJoiner - {phone}</b>\n\n"
        text += "Автоматическое добавление в чаты Telegram\n\n"
        text += "<b>Доступные функции:</b>\n"
        text += "➕ Добавить один чат\n"
        text += "📝 Добавить список чатов\n\n"
        text += "👇 <b>Выберите действие:</b>"

        keyboard = self.get_chat_joiner_keyboard()
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        await callback.answer()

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

    async def get_user_client_from_unified(self, user_id: int, phone: str) -> Optional[object]:
        """Получает Telethon клиент для аккаунта из единой базы"""
        try:
            from unified_accounts import UnifiedAccountsDB
            from telethon import TelegramClient
            from telethon.sessions import StringSession

            account = await UnifiedAccountsDB.get_account_by_phone(phone)
            if not account:
                logging.error(f"Account {phone} not found in unified database")
                return None

            # Создаем клиент с сессией из базы
            import config

            # Получаем прокси для пользователя
            proxy = None
            if hasattr(self.main_manager, 'account_manager') and hasattr(self.main_manager.account_manager, 'proxy_manager'):
                proxy = self.main_manager.account_manager.proxy_manager.get_telethon_proxy(user_id)

            client = TelegramClient(
                StringSession(account.session_string),
                api_id=config.TELETHON_API_ID,
                api_hash=config.TELETHON_API_HASH,
                device_model="Desktop",
                system_version="Windows 10",
                app_version="1.0",
                lang_code="en",
                system_lang_code="en",
                proxy=proxy
            )

            logging.info(f"Created Telethon client for {phone}")
            return client

        except Exception as e:
            logging.error(f"Error creating client for {phone}: {e}")
            return None

    def parse_chat_link(self, link: str) -> tuple[Optional[str], bool]:
        """Парсинг ссылки на чат и извлечение username или hash"""
        link = link.strip()

        # Проверяем приватные ссылки (с плюсом)
        private_pattern = r't\.me/\+([a-zA-Z0-9_-]+)'
        private_match = re.search(private_pattern, link)
        if private_match:
            hash_part = private_match.group(1)
            return hash_part, True  # True означает приватная ссылка

        # Паттерны для обычных ссылок
        patterns = [
            r't\.me/([a-zA-Z0-9_]+)',           # t.me/username
            r'telegram\.me/([a-zA-Z0-9_]+)',    # telegram.me/username
            r'@([a-zA-Z0-9_]+)',                # @username
            r'([a-zA-Z0-9_]+)$'                 # просто username
        ]

        for pattern in patterns:
            match = re.search(pattern, link)
            if match:
                username = match.group(1)
                # Проверяем, что это не пустая строка
                if username and len(username) > 0:
                    return username, False  # False означает обычная ссылка

        return None, False

    async def add_chat_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Добавление одного чата"""
        # Проверяем, что аккаунт выбран
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await callback.message.edit_text(
                "❌ <b>Ошибка</b>\n\nНе выбран аккаунт. Вернитесь к выбору аккаунта.",
                reply_markup=self.get_chat_joiner_keyboard(),
                parse_mode="HTML"
            )
            await callback.answer()
            return

        # Убеждаемся, что аккаунт сохранен в состоянии
        await state.update_data(selected_phone=phone)

        text = "➕ <b>Добавление в чат</b>\n\n"
        text += "Отправьте ссылку на чат или канал:\n\n"
        text += "<b>Поддерживаемые форматы:</b>\n"
        text += "• <code>t.me/chatname</code> - публичный чат\n"
        text += "• <code>t.me/+hash</code> - приватная ссылка\n"
        text += "• <code>telegram.me/chatname</code>\n"
        text += "• <code>@chatname</code>\n"
        text += "• <code>chatname</code>"

        await callback.message.edit_text(text, reply_markup=self.get_back_keyboard(), parse_mode="HTML")
        await state.set_state(ChatJoinerStates.waiting_for_chat)
        await callback.answer()

    async def add_chat_list_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Добавление списка чатов"""
        # Проверяем, что аккаунт выбран
        data = await state.get_data()
        phone = data.get('selected_phone')

        if not phone:
            await callback.message.edit_text(
                "❌ <b>Ошибка</b>\n\nНе выбран аккаунт. Вернитесь к выбору аккаунта.",
                reply_markup=self.get_chat_joiner_keyboard(),
                parse_mode="HTML"
            )
            await callback.answer()
            return

        # Убеждаемся, что аккаунт сохранен в состоянии
        await state.update_data(selected_phone=phone)

        text = "📝 <b>Добавление списка чатов</b>\n\n"
        text += "Отправьте список ссылок на чаты (каждая с новой строки):\n\n"
        text += "<b>Пример:</b>\n"
        text += "<code>t.me/chat1\n"
        text += "t.me/+privateHash123\n"
        text += "@chat2\n"
        text += "telegram.me/chat3\n"
        text += "chat4</code>"

        await callback.message.edit_text(text, reply_markup=self.get_back_keyboard(), parse_mode="HTML")
        await state.set_state(ChatJoinerStates.waiting_for_chat_list)
        await callback.answer()

    async def back_to_main_callback(self, callback: types.CallbackQuery, state: FSMContext):
        """Возврат к главному меню chat joiner бота"""
        data = await state.get_data()
        phone = data.get('selected_phone')

        if phone:
            # Убеждаемся, что аккаунт сохранен в состоянии
            await state.update_data(selected_phone=phone)

            # Показываем главное меню chat joiner бота
            text = f"➕ <b>AutoChatJoiner - {phone}</b>\n\n"
            text += "Автоматическое добавление в чаты Telegram\n\n"
            text += "<b>Доступные функции:</b>\n"
            text += "➕ Добавить один чат\n"
            text += "📝 Добавить список чатов\n\n"
            text += "👇 <b>Выберите действие:</b>"

            keyboard = self.get_chat_joiner_keyboard()
            await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        else:
            # Если нет выбранного аккаунта, возвращаемся к списку аккаунтов
            await self.main_manager.account_manager.show_accounts_menu(callback, state)

        # НЕ очищаем состояние, чтобы сохранить selected_phone
        await callback.answer()

    async def process_chat_input(self, message: types.Message, state: FSMContext):
        """Обработка ввода одного чата для добавления"""
        chat_input = message.text.strip()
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

        # Парсим ссылку на чат
        chat_identifier, is_private = self.parse_chat_link(chat_input)
        if not chat_identifier:
            await self.delete_and_send(message, "❌ <b>Неверный формат</b>\n\nИспользуйте правильную ссылку на чат.", self.get_back_keyboard())
            return

        # Добавляемся в чат
        text = "⚡ <b>Добавление в чат...</b>"
        join_msg = await self.delete_and_send(message, text, None)

        try:
            await client.connect()

            # Пытаемся присоединиться к чату
            from telethon.tl.functions.channels import JoinChannelRequest
            from telethon.tl.functions.messages import ImportChatInviteRequest
            from telethon.errors import FloodWaitError, ChannelPrivateError, UserAlreadyParticipantError

            try:
                if is_private:
                    # Для приватных ссылок используем ImportChatInviteRequest
                    result = await client(ImportChatInviteRequest(chat_identifier))

                    # Проверяем результат для приватных ссылок
                    if hasattr(result, 'chats') and result.chats:
                        chat = result.chats[0]
                        chat_title = getattr(chat, 'title', 'Unknown')
                        chat_display = f"<code>{chat_title}</code>"
                        text = f"✅ <b>Успешно добавлен в чат</b>\n\n📱 {chat_display}\n🔗 <code>{chat_input}</code>"
                        logging.info(f"Successfully joined private chat {chat_identifier}: {chat_title}")
                    else:
                        chat_display = f"<code>{chat_input}</code>"
                        text = f"❌ <b>Не удалось вступить в чат</b>\n\n📱 {chat_display}\n\n<i>Ссылка может быть недействительной или истекшей</i>"
                        logging.error(f"Failed to join private chat {chat_identifier}: no chat in result")
                else:
                    # Для обычных чатов
                    chat_entity = await client.get_entity(chat_identifier)
                    await client(JoinChannelRequest(chat_entity))

                    chat_display = f"<code>@{chat_identifier}</code>"
                    if hasattr(chat_entity, 'title'):
                        chat_display = f"<code>{chat_entity.title}</code> (@{chat_identifier})"

                    text = f"✅ <b>Успешно добавлен в чат</b>\n\n📱 {chat_display}"
                    logging.info(f"Successfully joined chat {chat_identifier}")

                await client.disconnect()

            except UserAlreadyParticipantError:
                await client.disconnect()
                display_name = f"<code>@{chat_identifier}</code>" if not is_private else f"<code>{chat_input}</code>"
                text = f"ℹ️ <b>Уже участник чата</b>\n\n📱 {display_name}"
                logging.info(f"Already participant in {chat_identifier}")

            except ChannelPrivateError:
                await client.disconnect()
                display_name = f"<code>@{chat_identifier}</code>" if not is_private else f"<code>{chat_input}</code>"
                text = f"❌ <b>Чат недоступен</b>\n\n📱 {display_name}\n\n<i>Чат приватный или требует приглашение</i>"
                logging.error(f"Chat {chat_identifier} is private")

            except FloodWaitError as e:
                await client.disconnect()
                minutes = e.seconds // 60
                display_name = f"<code>@{chat_identifier}</code>" if not is_private else f"<code>{chat_input}</code>"
                text = f"⏰ <b>Ограничение Telegram</b>\n\n📱 {display_name}\n\nПодождите {minutes} минут перед следующей попыткой."
                logging.warning(f"FloodWait {e.seconds} seconds for {chat_identifier}")

            except Exception as e:
                await client.disconnect()
                error_message = str(e)
                display_name = f"<code>@{chat_identifier}</code>" if not is_private else f"<code>{chat_input}</code>"

                # Проверяем, является ли это заявкой на вступление
                if "You have successfully requested to join" in error_message or "successfully requested to join" in error_message:
                    text = f"📝 <b>Подана заявка на вступление</b>\n\n📱 {display_name}\n\n<i>Ожидайте одобрения администратора</i>"
                    logging.info(f"Join request sent for {chat_identifier}")
                else:
                    text = f"❌ <b>Ошибка добавления</b>\n\n📱 {display_name}\n\n<i>{error_message}</i>"
                    logging.error(f"Error joining {chat_identifier}: {e}")

        except Exception as e:
            logging.error(f"Error connecting to join chat {chat_identifier}: {e}")
            try:
                await client.disconnect()
            except:
                pass
            text = f"❌ <b>Ошибка подключения</b>\n\nНе удалось подключиться к Telegram."

        await join_msg.edit_text(text, reply_markup=self.get_chat_joiner_keyboard(), parse_mode="HTML")
        # НЕ очищаем состояние, чтобы сохранить selected_phone

    async def process_chat_list(self, message: types.Message, state: FSMContext):
        """Обработка списка чатов для добавления"""
        chat_list = message.text.strip()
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
        chat_lines = [line.strip() for line in chat_list.split('\n') if line.strip()]

        if not chat_lines:
            await self.delete_and_send(message, "❌ <b>Пустой список</b>\n\nВведите хотя бы одну ссылку на чат.", self.get_back_keyboard())
            return

        # Показываем прогресс
        text = f"⚡ <b>Добавление в чаты...</b>\n\nВсего: {len(chat_lines)}\nПрогресс: 0/{len(chat_lines)}"
        status_msg = await self.delete_and_send(message, text, None)

        joined_count = 0
        failed_count = 0
        already_joined = 0
        join_requests = 0
        flood_wait_delay = 0
        results = []

        try:
            await client.connect()

            for i, chat_input in enumerate(chat_lines, 1):
                # Обновляем статус
                progress_text = f"⚡ <b>Добавление в чаты...</b>\n\n"
                progress_text += f"Прогресс: {i}/{len(chat_lines)}\n"
                progress_text += f"Текущий: {chat_input}"

                try:
                    await status_msg.edit_text(progress_text, parse_mode="HTML")
                except:
                    pass

                # Парсим ссылку на чат
                chat_identifier, is_private = self.parse_chat_link(chat_input)
                if not chat_identifier:
                    results.append(f"❌ <code>{chat_input}</code> - неверный формат")
                    failed_count += 1
                    continue

                # Пытаемся присоединиться к чату
                try:
                    from telethon.tl.functions.channels import JoinChannelRequest
                    from telethon.tl.functions.messages import ImportChatInviteRequest
                    from telethon.errors import FloodWaitError, ChannelPrivateError, UserAlreadyParticipantError

                    if is_private:
                        # Для приватных ссылок используем ImportChatInviteRequest
                        result = await client(ImportChatInviteRequest(chat_identifier))

                        # Детальное логирование результата
                        logging.info(f"ImportChatInviteRequest result for {chat_identifier}: {type(result)}")
                        if hasattr(result, 'chats'):
                            logging.info(f"Chats in result: {len(result.chats) if result.chats else 0}")
                        if hasattr(result, 'users'):
                            logging.info(f"Users in result: {len(result.users) if result.users else 0}")

                        # Проверяем результат для приватных ссылок
                        if hasattr(result, 'chats') and result.chats:
                            chat = result.chats[0]
                            chat_title = getattr(chat, 'title', 'Unknown')
                            chat_id = getattr(chat, 'id', 'Unknown')
                            results.append(f"✅ <code>{chat_input}</code> - {chat_title}")
                            joined_count += 1
                            logging.info(f"Successfully joined private chat {chat_identifier}: {chat_title} (ID: {chat_id})")
                        else:
                            results.append(f"❌ <code>{chat_input}</code> - не удалось вступить")
                            failed_count += 1
                            logging.error(f"Failed to join private chat {chat_identifier}: no chat in result or empty chats list")
                    else:
                        # Для обычных чатов
                        chat_entity = await client.get_entity(chat_identifier)
                        await client(JoinChannelRequest(chat_entity))

                        chat_title = getattr(chat_entity, 'title', chat_identifier)
                        results.append(f"✅ <code>{chat_input}</code> - {chat_title}")
                        joined_count += 1
                        logging.info(f"Successfully joined chat {chat_identifier}: {chat_title}")

                    # Задержка между добавлениями (2-4 секунды)
                    import random
                    delay = random.uniform(2, 4)
                    await asyncio.sleep(delay)

                except UserAlreadyParticipantError:
                    results.append(f"ℹ️ <code>{chat_input}</code> - уже участник")
                    already_joined += 1
                    logging.info(f"Already participant in {chat_identifier}")

                except ChannelPrivateError:
                    results.append(f"❌ <code>{chat_input}</code> - приватный")
                    failed_count += 1
                    logging.error(f"Chat {chat_identifier} is private")

                except FloodWaitError as e:
                    # Обрабатываем FloodWait - ждем и продолжаем
                    wait_seconds = e.seconds
                    minutes = wait_seconds // 60
                    results.append(f"⏰ <code>{chat_input}</code> - ожидание {minutes}м {wait_seconds % 60}с")
                    flood_wait_delay = max(flood_wait_delay, wait_seconds)

                    # Обновляем статус с информацией об ожидании
                    progress_text = f"⏰ <b>FloodWait - ожидание...</b>\n\n"
                    progress_text += f"Прогресс: {i}/{len(chat_lines)}\n"
                    progress_text += f"Ожидание: {minutes}м {wait_seconds % 60}с\n"
                    progress_text += f"Текущий: {chat_input}"

                    try:
                        await status_msg.edit_text(progress_text, parse_mode="HTML")
                    except:
                        pass

                    # Ждем указанное время
                    await asyncio.sleep(wait_seconds)

                    # Пытаемся снова после ожидания
                    try:
                        if is_private:
                            result = await client(ImportChatInviteRequest(chat_identifier))
                            # Проверяем результат для приватных ссылок
                            if hasattr(result, 'chats') and result.chats:
                                chat = result.chats[0]
                                chat_title = getattr(chat, 'title', 'Unknown')
                                results[-1] = f"✅ <code>{chat_input}</code> - {chat_title} (после ожидания)"
                                joined_count += 1
                                logging.info(f"Successfully joined private chat {chat_identifier} after FloodWait: {chat_title}")
                            else:
                                results[-1] = f"❌ <code>{chat_input}</code> - не удалось вступить (после ожидания)"
                                logging.error(f"Failed to join private chat {chat_identifier} after FloodWait: no chat in result")
                        else:
                            chat_entity = await client.get_entity(chat_identifier)
                            await client(JoinChannelRequest(chat_entity))
                            chat_title = getattr(chat_entity, 'title', chat_identifier)
                            results[-1] = f"✅ <code>{chat_input}</code> - {chat_title} (после ожидания)"
                            joined_count += 1
                            logging.info(f"Successfully joined {chat_identifier} after FloodWait: {chat_title}")
                    except Exception as retry_e:
                        # Если снова ошибка, оставляем как FloodWait
                        logging.warning(f"Still failed after FloodWait for {chat_identifier}: {retry_e}")

                    logging.warning(f"FloodWait {wait_seconds} seconds for {chat_identifier}")

                except Exception as e:
                    error_message = str(e)

                    # Проверяем, является ли это заявкой на вступление
                    if "You have successfully requested to join" in error_message or "successfully requested to join" in error_message:
                        results.append(f"📝 <code>{chat_input}</code> - заявка подана")
                        join_requests += 1
                        logging.info(f"Join request sent for {chat_identifier}")
                    else:
                        results.append(f"❌ <code>{chat_input}</code> - ошибка")
                        failed_count += 1
                        logging.error(f"Error joining {chat_identifier}: {e}")

            await client.disconnect()

        except Exception as e:
            logging.error(f"Error in chat list processing: {e}")
            try:
                await client.disconnect()
            except:
                pass

        # Показываем результат
        result_text = f"📊 <b>Результат добавления в чаты</b>\n\n"
        result_text += f"✅ Добавлено: {joined_count}\n"
        result_text += f"ℹ️ Уже участник: {already_joined}\n"
        if join_requests > 0:
            result_text += f"📝 Заявки поданы: {join_requests}\n"
        result_text += f"❌ Ошибок: {failed_count}\n\n"

        if flood_wait_delay > 0:
            minutes = flood_wait_delay // 60
            result_text += f"⏰ <b>FloodWait:</b> {minutes} мин\n\n"

        if len(results) <= 10:
            result_text += "Детали:\n" + "\n".join(results)
        else:
            result_text += "Детали (первые 10):\n" + "\n".join(results[:10])
            result_text += f"\n... и еще {len(results) - 10}"

        await status_msg.edit_text(result_text, reply_markup=self.get_chat_joiner_keyboard(), parse_mode="HTML")
        # НЕ очищаем состояние, чтобы сохранить selected_phone
