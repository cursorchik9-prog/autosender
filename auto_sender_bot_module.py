import asyncio
import logging
import random
import json
import math
from typing import Optional, List
from aiogram import types, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import StateFilter
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from html import escape

from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import (
    FloodWaitError, AuthKeyUnregisteredError, SessionRevokedError, 
    PhoneCodeInvalidError, PhoneNumberBannedError, ChatWriteForbiddenError,
    ChannelPrivateError, UserBannedInChannelError, ChatAdminRequiredError
)
from telethon.errors import RPCError

from unified_accounts import UnifiedAccountsDB

class AutoSenderStates(StatesGroup):
    waiting_for_chat_count = State()
    waiting_for_batch_percent = State()
    waiting_for_interval = State()
    waiting_for_text = State() # Общее состояние для всех текстов
    waiting_for_delay = State()
    last_batch_log_id = State()

ACTIVITY_THRESHOLD = 5

class AutoSenderBotManager:
    def __init__(self, bot, dp, main_manager):
        self.bot = bot
        self.dp = dp
        self.main_manager = main_manager
        self.send_tasks = {}
        self.register_handlers()

    async def restart_interrupted_tasks(self):
        """Перезапускает задачи, которые были прерваны перезапуском бота."""
        logging.info("Проверка на наличие прерванных задач AutoSender...")
        started_tasks = await UnifiedAccountsDB.get_all_started_sender_settings()

        if not started_tasks:
            logging.info("Не найдено прерванных задач AutoSender для перезапуска.")
            return

        for task_settings in started_tasks:
            user_id = task_settings['user_id']
            phone = task_settings['phone']
            logging.info(f"Перезапуск рассылки для аккаунта {phone} (пользователь {user_id})...")
            
            try:
                # Нам не нужны реальные message и state для перезапуска,
                # так как вся логика опирается на данные из БД.
                # Создаем "пустышки" только для совместимости сигнатуры.
                mock_state = self.dp.fsm.resolve_context(self.bot, user_id, user_id)
                mock_message = types.Message(message_id=0, date=0, chat=types.Chat(id=user_id, type="private"))

                key = f"{user_id}_{phone}"
                task = asyncio.create_task(self.send_messages_task(user_id, phone, mock_message, mock_state))
                self.send_tasks[key] = task
                task.add_done_callback(lambda t, key=key: self.send_tasks.pop(key, None))
            except Exception as e:
                logging.error(f"Не удалось перезапустить задачу AutoSender для {phone}: {e}")
                await UnifiedAccountsDB.update_sender_setting(user_id, phone, 'status', 'stopped')

    def register_handlers(self):
        # Основные настройки
        self.dp.callback_query(F.data.startswith("set_chat_count_"))(self.set_chat_count)
        self.dp.callback_query(F.data.startswith("chat_count_all_"))(self.chat_count_all)
        self.dp.callback_query(F.data.startswith("set_batch_percent_"))(self.set_batch_percent)
        self.dp.callback_query(F.data.startswith("set_interval_"))(self.set_interval)
        self.dp.callback_query(F.data.startswith("set_delay_"))(self.set_delay)
        self.dp.callback_query(F.data.startswith("set_mode_"))(self.set_mode)
        self.dp.callback_query(F.data.startswith("smart_delay_"))(self.smart_delay)
        self.dp.callback_query(F.data.startswith("manual_delay_"))(self.manual_delay)
        self.dp.callback_query(F.data.startswith("start_spam_"))(self.start_spam)
        self.dp.callback_query(F.data.startswith("stop_spam_"))(self.stop_spam)
        self.dp.callback_query(F.data.startswith("update_chats_"))(self.update_chats_callback)
        self.dp.callback_query(F.data.startswith("explain_batch_"))(self.explain_batch)
        self.dp.callback_query(F.data.startswith("back_to_sender_"))(self.show_sender_settings_from_callback)

        # Новые хендлеры для управления текстами
        self.dp.callback_query(F.data.startswith("manage_texts_"))(self.manage_texts_menu)
        self.dp.callback_query(F.data.startswith("edit_text_slot_"))(self.edit_text_slot)
        self.dp.callback_query(F.data.startswith("clear_text_slot_"))(self.clear_text_slot)

        # Message Handlers
        self.dp.message(StateFilter(AutoSenderStates.waiting_for_chat_count))(self.set_chat_count_value)
        self.dp.message(StateFilter(AutoSenderStates.waiting_for_batch_percent))(self.set_batch_percent_value)
        self.dp.message(StateFilter(AutoSenderStates.waiting_for_interval))(self.set_interval_value)
        self.dp.message(StateFilter(AutoSenderStates.waiting_for_text))(self.set_text_value)
        self.dp.message(StateFilter(AutoSenderStates.waiting_for_delay))(self.set_delay_value)

    async def get_account_settings(self, user_id: int, phone: str) -> dict:
        return await UnifiedAccountsDB.get_or_create_sender_settings(user_id, phone)

    async def update_account_setting(self, user_id: int, phone: str, setting: str, value):
        await UnifiedAccountsDB.update_sender_setting(user_id, phone, setting, value)

    def get_active_texts(self, settings: dict) -> List[str]:
        """Возвращает список непустых текстов из настроек."""
        all_texts = [settings.get(f'text_{i}') for i in range(1, 6)]
        return [text for text in all_texts if text]

    async def get_settings_keyboard(self, user_id: int, phone: str) -> InlineKeyboardMarkup:
        settings = await self.get_account_settings(user_id, phone)
        active_texts_count = len(self.get_active_texts(settings))

        keyboard = [
            [
                InlineKeyboardButton(text="💬 Чаты", callback_data=f"set_chat_count_{phone}"),
                InlineKeyboardButton(text="📊 Диапазон", callback_data=f"set_batch_percent_{phone}"),
            ],
            [
                InlineKeyboardButton(text="⏰ Интервал", callback_data=f"set_interval_{phone}"),
                InlineKeyboardButton(text=f"📝 Тексты ({active_texts_count}/5)", callback_data=f"manage_texts_{phone}"),
            ],
            [
                InlineKeyboardButton(
                    text="🦾 Умная задержка" if settings['smart_delay'] else "⏳ Задержка",
                    callback_data=f"set_delay_{phone}"),
                InlineKeyboardButton(
                    text="🔄 Поочередно" if settings['mode'] == "alternately" else "🎲 Случайно",
                    callback_data=f"set_mode_{phone}"
                ),
            ],
            [
                InlineKeyboardButton(text="ℹ️ О диапазоне", callback_data=f"explain_batch_{phone}"),
                InlineKeyboardButton(text="🔄 Обновить чаты", callback_data=f"update_chats_{phone}"),
            ],
            [
                InlineKeyboardButton(
                    text="▶️ Запуск рассылки" if settings['status'] == 'stopped' else "⏹ Остановить рассылку",
                    callback_data=f"{'start_spam_' if settings['status'] == 'stopped' else 'stop_spam_'}{phone}"
                ),
            ],
            [
                InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_accounts"),
            ]
        ]
        return InlineKeyboardMarkup(inline_keyboard=keyboard)

    async def start_with_account(self, callback: types.CallbackQuery, state: FSMContext, phone: str):
        await state.update_data(selected_phone=phone)
        # При первом входе в меню, мы должны удалить сообщение со списком аккаунтов
        # и отправить новое, т.к. редактировать его нельзя (у него другая структура).
        await callback.message.delete()
        await self.show_sender_settings(callback.from_user.id, phone, state, message_to_edit=None)

    async def show_sender_settings(self, user_id: int, phone: str, state: FSMContext, message_to_edit: Optional[types.Message]):
        """
        Отображает главное меню настроек.
        Если 'message_to_edit' передан, редактирует его.
        Если 'message_to_edit' is None, отправляет новое сообщение.
        """
        settings = await self.get_account_settings(user_id, phone)
        active_texts = self.get_active_texts(settings)
        
        try:
            cached_chats = json.loads(settings['chat_list_json']) if settings['chat_list_json'] else []
        except (json.JSONDecodeError, TypeError):
            cached_chats = []

        chat_count_display = "Все" if settings.get('chat_count', -1) <= 0 else settings['chat_count']
        text_lines = [f"💬 <b>Чатов для рассылки:</b> <code>{chat_count_display}</code>",
                      f"📊 <b>Диапазон:</b> <code>{settings['batch_percent']}%</code>",
                      f"⏰ <b>Интервал:</b> <code>{settings['interval']} мин</code>",
                      f"📝 <b>Активных текстов:</b> <code>{len(active_texts)} из 5</code>",
                      f"📂 <b>Кэшировано групп:</b> <code>{len(cached_chats)}</code>",
                      f"⏳ <b>Задержка:</b> <code>{'умная (6-12 сек)' if settings['smart_delay'] else str(settings['delay']) + ' сек'}</code>",
                      f"🔄 <b>Режим:</b> <code>{'Поочередно' if settings['mode']=='alternately' else 'Случайно'}</code>",
                      f"📦 <b>Статус рассылки:</b> <code>{'Запущена' if settings['status']=='started' else 'Остановлена'}</code>"]

        full_text = f"🔧 <b>Настройки аккаунта <u>{phone}</u></b>\n──────────────\n" + "\n".join(text_lines) + "\n──────────────"
        keyboard = await self.get_settings_keyboard(user_id, phone)

        if message_to_edit:
            # Редактируем существующее сообщение (стандартное поведение для кнопок "Назад")
            await message_to_edit.edit_text(full_text, reply_markup=keyboard, parse_mode="HTML")
        else:
            # Отправляем новое сообщение (нужно при первом входе в меню)
            new_menu = await self.bot.send_message(user_id, full_text, reply_markup=keyboard, parse_mode="HTML")
            await state.update_data(main_menu_id=new_menu.message_id)

    async def show_sender_settings_from_callback(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        await state.update_data(selected_phone=phone)
        await self.show_sender_settings(callback.from_user.id, phone, state, message_to_edit=callback.message)

    # --- УПРАВЛЕНИЕ ТЕКСТАМИ ---
    async def get_texts_management_keyboard(self, user_id: int, phone: str) -> InlineKeyboardMarkup:
        """Создает клавиатуру для меню управления текстами."""
        buttons = []
        for i in range(1, 6):
            buttons.append([
                InlineKeyboardButton(text=f"📝 Изменить Текст {i}", callback_data=f"edit_text_slot_{i}_{phone}"),
                InlineKeyboardButton(text="🗑 Очистить", callback_data=f"clear_text_slot_{i}_{phone}")
            ])
        
        buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")])
        return InlineKeyboardMarkup(inline_keyboard=buttons)

    async def manage_texts_menu(self, callback: types.CallbackQuery, state: FSMContext):
        """Показывает меню управления текстами с предпросмотром."""
        phone = callback.data.split("_")[-1]
        user_id = callback.from_user.id
        settings = await self.get_account_settings(user_id, phone)

        # Формируем текст с превью
        text_previews = []
        for i in range(1, 6):
            text = settings.get(f'text_{i}')
            if text:
                # Убираем переносы строк для превью и экранируем HTML
                preview_text = text.replace('\n', ' ')
                preview = (escape(preview_text)[:40] + '…') if len(preview_text) > 40 else escape(preview_text)
                text_previews.append(f"<b>Текст {i}:</b>\n<i>«{preview}»</i>")
            else:
                text_previews.append(f"<b>Текст {i}:</b> <i>(пусто)</i>")
        
        message_body = "\n\n".join(text_previews)
        final_text = f"⚙️ <b>Управление текстами</b>\n\n{message_body}"

        keyboard = await self.get_texts_management_keyboard(user_id, phone)
        
        await callback.message.edit_text(final_text, reply_markup=keyboard, parse_mode="HTML")
        await callback.answer()

    async def edit_text_slot(self, callback: types.CallbackQuery, state: FSMContext):
        """Начинает процесс редактирования текста для выбранного слота."""
        parts = callback.data.split("_")
        slot_number = int(parts[3])
        phone = parts[4]

        await state.set_state(AutoSenderStates.waiting_for_text)
        await state.update_data(
            editing_phone=phone, 
            editing_text_slot=slot_number,
            prompt_message_id=callback.message.message_id
        )

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"manage_texts_{phone}")]
        ])
        
        await callback.message.edit_text(
            f"Пришлите новый текст для слота <b>№{slot_number}</b> (поддерживается HTML).",
            reply_markup=keyboard,
            parse_mode="HTML"
        )
        await callback.answer()

    async def clear_text_slot(self, callback: types.CallbackQuery, state: FSMContext):
        """Очищает текст в выбранном слоте и обновляет меню."""
        parts = callback.data.split("_")
        slot_number = int(parts[3])
        phone = parts[4]
        user_id = callback.from_user.id

        await self.update_account_setting(user_id, phone, f'text_{slot_number}', None)
        
        await callback.message.edit_text(
            f"✅ Текст №{slot_number} очищен!",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="◀️ К текстам", callback_data=f"manage_texts_{phone}")
            ]]),
            parse_mode="HTML"
        )
        await callback.answer()

    async def set_text_value(self, message: types.Message, state: FSMContext):
        """Сохраняет введенный текст и возвращает в главное меню."""
        data = await state.get_data()
        phone = data["editing_phone"]
        slot_number = data["editing_text_slot"]
        prompt_message_id = data["prompt_message_id"]
        user_id = message.from_user.id

        await message.delete() # Удаляем сообщение пользователя с текстом
        await self.update_account_setting(user_id, phone, f'text_{slot_number}', message.text.strip())
        
        await state.clear()
        await state.update_data(selected_phone=phone)

        await self.bot.edit_message_text(
            f"✅ Текст для слота №{slot_number} успешно сохранен!",
            chat_id=user_id,
            message_id=prompt_message_id,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="◀️ К текстам", callback_data=f"manage_texts_{phone}"),
                InlineKeyboardButton(text="⬅️ К настройкам", callback_data=f"back_to_sender_{phone}")
            ]]),
            parse_mode="HTML"
        )

    # --- ОСТАЛЬНЫЕ НАСТРОЙКИ ---
    async def set_chat_count(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="♾️ Все чаты", callback_data=f"chat_count_all_{phone}")],
            [InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"back_to_sender_{phone}")]
        ])
        
        await callback.message.edit_text(
            "Введите количество чатов для рассылки (например: 50):",
            reply_markup=keyboard
        )
        
        await state.set_state(AutoSenderStates.waiting_for_chat_count)
        await state.update_data(
            editing_phone=phone,
            prompt_message_id=callback.message.message_id
        )

    async def set_chat_count_value(self, message: types.Message, state: FSMContext):
        data = await state.get_data()
        phone = data["editing_phone"]
        prompt_message_id = data["prompt_message_id"]
        
        await message.delete()

        try:
            value = int(message.text.strip())
            if value <= 0:
                raise ValueError("Значение должно быть положительным")
        except (ValueError, TypeError):
            await self.bot.edit_message_text(
                "⚠️ Ошибка: введите положительное целое число.", 
                chat_id=message.from_user.id,
                message_id=prompt_message_id,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"back_to_sender_{phone}")]]))
            return

        await self.update_account_setting(message.from_user.id, phone, 'chat_count', value)
        
        await state.clear()
        await state.update_data(selected_phone=phone)
        
        await self.bot.edit_message_text(
            f"✅ Количество чатов установлено: <b>{value}</b>",
            chat_id=message.from_user.id,
            message_id=prompt_message_id,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")]]),
            parse_mode="HTML"
        )
    
    async def set_batch_percent(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        
        await callback.message.edit_text(
            "Введите процент чатов в диапазоне (например: 30):",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"back_to_sender_{phone}")]])
        )
        
        await state.set_state(AutoSenderStates.waiting_for_batch_percent)
        await state.update_data(
            editing_phone=phone,
            prompt_message_id=callback.message.message_id
        )

    async def set_batch_percent_value(self, message: types.Message, state: FSMContext):
        data = await state.get_data()
        phone = data["editing_phone"]
        prompt_message_id = data["prompt_message_id"]

        await message.delete()

        try:
            value = float(message.text.strip())
            if not (0 < value <= 100): raise ValueError
        except (ValueError, TypeError):
            await self.bot.edit_message_text(
                "⚠️ Ошибка: введите число от 1 до 100.", 
                chat_id=message.from_user.id,
                message_id=prompt_message_id,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"back_to_sender_{phone}")]]))
            return

        await self.update_account_setting(message.from_user.id, phone, 'batch_percent', value)

        await state.clear()
        await state.update_data(selected_phone=phone)

        await self.bot.edit_message_text(
            f"✅ Диапазон установлен: <b>{value}%</b>",
            chat_id=message.from_user.id,
            message_id=prompt_message_id,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")]]),
            parse_mode="HTML"
        )
        
    async def set_interval(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        await callback.message.edit_text(
            "Введите интервал между рассылками в минутах (например: 5):",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"back_to_sender_{phone}")]])
        )
        await state.set_state(AutoSenderStates.waiting_for_interval)
        await state.update_data(
            editing_phone=phone,
            prompt_message_id=callback.message.message_id
        )

    async def set_interval_value(self, message: types.Message, state: FSMContext):
        data = await state.get_data()
        phone = data["editing_phone"]
        prompt_message_id = data["prompt_message_id"]

        await message.delete()

        try:
            value = int(message.text.strip())
            if value < 1: raise ValueError
        except (ValueError, TypeError):
            await self.bot.edit_message_text(
                "⚠️ Ошибка: введите положительное целое число (минуты).", 
                chat_id=message.from_user.id,
                message_id=prompt_message_id,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"back_to_sender_{phone}")]]))
            return
        
        await self.update_account_setting(message.from_user.id, phone, 'interval', value)

        await state.clear()
        await state.update_data(selected_phone=phone)

        await self.bot.edit_message_text(
            f"✅ Интервал установлен: <b>{value} мин.</b>",
            chat_id=message.from_user.id,
            message_id=prompt_message_id,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")]]),
            parse_mode="HTML"
        )
    
    async def set_delay(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🦾 Умная задержка (рандом 6-12 сек)", callback_data=f"smart_delay_{phone}")],
            [InlineKeyboardButton(text="⏳ Ввести вручную", callback_data=f"manual_delay_{phone}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")]
        ])
        await callback.message.edit_text(
            "Выберите режим задержки...", 
            reply_markup=keyboard
        )

    async def smart_delay(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        user_id = callback.from_user.id
        await self.update_account_setting(user_id, phone, 'smart_delay', True)
        await self.update_account_setting(user_id, phone, 'delay', 6)
        
        await callback.message.edit_text(
            "✅ Включена умная задержка (6-12 сек)",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")]]),
            parse_mode="HTML"
        )
        await callback.answer()
        await state.update_data(selected_phone=phone)

    async def manual_delay(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        await callback.message.edit_text(
            "Введите задержку (секунд):",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"back_to_sender_{phone}")]]))
        await state.set_state(AutoSenderStates.waiting_for_delay)
        await state.update_data(
            editing_phone=phone,
            prompt_message_id=callback.message.message_id
        )

    async def set_delay_value(self, message: types.Message, state: FSMContext):
        data = await state.get_data()
        phone = data["editing_phone"]
        prompt_message_id = data["prompt_message_id"]
        user_id = message.from_user.id

        await message.delete()
        
        try:
            value = int(message.text.strip())
            if value < 1: raise ValueError
        except (ValueError, TypeError):
            await self.bot.edit_message_text(
                "⚠️ Ошибка: введите положительное целое число (секунд).", 
                chat_id=user_id,
                message_id=prompt_message_id,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"back_to_sender_{phone}")]]))
            return

        await self.update_account_setting(user_id, phone, 'delay', value)
        await self.update_account_setting(user_id, phone, 'smart_delay', False)
        
        await state.clear()
        await state.update_data(selected_phone=phone)

        await self.bot.edit_message_text(
            f"✅ Задержка установлена: <b>{value} сек.</b>",
            chat_id=user_id,
            message_id=prompt_message_id,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")]]),
            parse_mode="HTML"
        )

    async def set_mode(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        user_id = callback.from_user.id
        settings = await self.get_account_settings(user_id, phone)
        new_mode = "random" if settings['mode'] == "alternately" else "alternately"
        await self.update_account_setting(user_id, phone, 'mode', new_mode)
        await callback.answer(f"Режим изменён на {'Случайно' if new_mode == 'random' else 'Поочередно'}.")
        
        await state.update_data(selected_phone=phone)
        await self.show_sender_settings(user_id, phone, state, message_to_edit=callback.message)

    async def explain_batch(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        settings = await self.get_account_settings(callback.from_user.id, phone)
        
        text = f"📊 <b>Как работает диапазон</b>\n\n"
        text += f"Диапазон определяет, какой процент чатов будет обработан за один раз перед паузой.\n\n"
        text += f"<b>Ваши текущие настройки:</b>\n"
        text += f"• Диапазон: <b>{settings['batch_percent']}%</b>\n"
        text += f"• Интервал: <b>{settings['interval']} мин.</b>\n\n"
        
        text += f"<b>Принцип работы:</b>\n"
        text += f"1. Бот выбирает <b>{settings.get('chat_count', 'N')}</b> случайных чатов для одного цикла рассылки.\n"
        text += f"2. Эти чаты делятся на небольшие группы (диапазоны) по <b>{settings['batch_percent']}%</b> от выбранного количества.\n"
        text += f"3. Бот отправляет сообщения в первую группу, затем ждет <b>{settings['interval']} мин.</b>\n"
        text += f"4. Затем переходит ко второй группе, снова ждет, и так далее.\n"
        text += f"5. После обработки всех групп чатов, сразу начинается новый цикл.\n\n"
        
        text += f"<b>Преимущества:</b>\n"
        text += f"• Снижение риска блокировки аккаунта\n"
        text += f"• Более естественный режим отправки\n"
        text += f"• Контроль нагрузки на аккаунт"
        
        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")]]
        ), parse_mode="HTML")

    # --- УПРАВЛЕНИЕ КЭШЕМ ЧАТОВ ---
    async def update_chats_callback(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        user_id = callback.from_user.id
        message = callback.message

        try:
            await message.edit_text(
                f"🔄 <b>Обновление списка групп для {phone}...</b>\n\nЭто может занять некоторое время.",
                reply_markup=None
            )
            await callback.answer()
        except Exception as e:
            logging.error(f"Не удалось изменить сообщение для статуса обновления: {e}")
            await callback.answer("Начинаю обновление...", show_alert=True)
            return

        client = None
        back_button = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")]
        ])

        try:
            client = await self.get_user_client_from_unified(user_id, phone)
            if not client:
                await message.edit_text(
                    "🚫 <b>Произошла ошибка:</b> Не удалось авторизовать клиент. "
                    "Пожалуйста, попробуйте удалить и снова добавить аккаунт.",
                    reply_markup=back_button
                )
                return
            
            all_dialogs = []
            logging.info(f"Начинаю сбор всех диалогов для {phone}...")
            async for dialog in client.iter_dialogs():
                if dialog.is_group:
                    all_dialogs.append(dialog.id)
            
            logging.info(f"Собрано {len(all_dialogs)} групп для {phone}.")
            
            chat_list_str = json.dumps(all_dialogs)
            await self.update_account_setting(user_id, phone, 'chat_list_json', chat_list_str)

            await message.edit_text(
                f"✅ <b>Список чатов обновлен!</b>\n\nНайдено и сохранено: <code>{len(all_dialogs)}</code> групп.",
                reply_markup=back_button
            )

        except Exception as e:
            logging.error(f"Ошибка при обновлении чатов для {phone}: {e}", exc_info=True)
            await message.edit_text(
                f"🚫 <b>Произошла ошибка при обновлении:</b>\n<code>{escape(str(e))}</code>",
                reply_markup=back_button
            )
        finally:
            if client and client.is_connected():
                await client.disconnect()

    # --- ЗАПУСК И ОСТАНОВКА РАССЫЛКИ ---
    async def start_spam(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        user_id = callback.from_user.id
        
        settings = await self.get_account_settings(user_id, phone)
        
        # Проверка текстов
        active_texts = self.get_active_texts(settings)
        if not active_texts:
            await callback.answer("❌ Нельзя запустить рассылку: не задан ни один текст!", show_alert=True)
            return
            
        # Проверка кэша чатов
        if not settings.get('chat_list_json'):
            await callback.answer("❌ Нельзя запустить рассылку: список чатов пуст. Сначала обновите его.", show_alert=True)
            return

        await self.update_account_setting(user_id, phone, 'status', 'started')
        await callback.answer("🚀 Рассылка ЗАПУЩЕНА!")
        await self.show_sender_settings(user_id, phone, state, message_to_edit=callback.message)

        key = f"{user_id}_{phone}"
        if key not in self.send_tasks or self.send_tasks[key].done():
            task = asyncio.create_task(self.send_messages_task(user_id, phone, callback.message, state))
            self.send_tasks[key] = task

    async def stop_spam(self, callback: types.CallbackQuery, state: FSMContext):
        phone = callback.data.split("_")[-1]
        user_id = callback.from_user.id
        await self.update_account_setting(user_id, phone, 'status', 'stopped')
        await callback.answer("⏹ Рассылка остановлена.")
        
        key = f"{user_id}_{phone}"
        if key in self.send_tasks:
            self.send_tasks[key].cancel()
        
        # Удаляем предыдущий итоговый отчет, если он есть
        data = await state.get_data()
        last_report_id = data.get("last_final_report_id")
        if last_report_id:
            try:
                await self.bot.delete_message(chat_id=user_id, message_id=last_report_id)
                await state.update_data(last_final_report_id=None)
            except Exception:
                pass
        
        # Отправляем новое меню настроек вместо редактирования старого
        # Это поместит его в самый низ чата
        await callback.message.delete()
        await self.show_sender_settings(user_id, phone, state, message_to_edit=None)

    async def send_messages_task(self, user_id: int, phone: str, message: types.Message, state: FSMContext):
        client = None
        report_message_id = None # Локальная переменная для ID отчета
        previous_final_report_id = None # ID предыдущего итогового отчета

        async def send_report(text):
            nonlocal report_message_id
            try:
                if report_message_id:
                    await self.bot.edit_message_text(text, user_id, report_message_id, parse_mode="HTML")
                else:
                    msg = await self.bot.send_message(user_id, text, parse_mode="HTML")
                    report_message_id = msg.message_id
            except TelegramBadRequest: # Если сообщение было удалено пользователем
                msg = await self.bot.send_message(user_id, text, parse_mode="HTML")
                report_message_id = msg.message_id

        # Удаляем предыдущий итоговый отчет, если он есть
        data = await state.get_data()
        last_report_id = data.get("last_final_report_id")
        if last_report_id:
            try:
                await self.bot.delete_message(chat_id=user_id, message_id=last_report_id)
            except Exception:
                pass

        try:
            client = await self.get_user_client_from_unified(user_id, phone)
            if not client:
                await send_report(f"🚫 **{phone}**: Не удалось создать клиент.")
                return
            me = await client.get_me()
            me_id = me.id
            logging.info(f"Клиент для {phone} ({me.first_name}) успешно подключен.")
            await send_report(f"✅ **{phone}**: Аккаунт успешно подключен. Начинаю рассылку...")

            cycle_number = 1
            while True: # --- ОСНОВНОЙ ЦИКЛ ПО ЦИКЛАМ ---
                settings = await self.get_account_settings(user_id, phone)
                if settings['status'] != 'started':
                    logging.info(f"[{phone}] Рассылка остановлена пользователем.")
                    break

                logging.info(f"[{phone}] Начинаю ЦИКЛ #{cycle_number}...")
                
                cycle_total_success, cycle_total_error, cycle_total_skip = 0, 0, 0

                all_chat_ids = json.loads(settings.get('chat_list_json', '[]'))
                
                eligible_for_cycle = all_chat_ids
                random.shuffle(eligible_for_cycle)
                
                chat_limit = settings.get('chat_count', 100)
                if chat_limit is None or chat_limit <= 0:
                    chats_for_this_cycle = eligible_for_cycle
                else:
                    chats_for_this_cycle = eligible_for_cycle[:chat_limit]
                
                # Разбиваем чаты на диапазоны
                batch_percent = settings.get('batch_percent', 100)
                if batch_percent <= 0 or batch_percent >= 100:
                    batches = [chats_for_this_cycle]  # Один большой диапазон
                else:
                    # Вычисляем размер одного диапазона
                    batch_size = math.ceil(len(chats_for_this_cycle) * (batch_percent / 100))
                    if batch_size <= 0:
                        batch_size = 1
                    
                    # Разбиваем на диапазоны
                    batches = []
                    for i in range(0, len(chats_for_this_cycle), batch_size):
                        batches.append(chats_for_this_cycle[i:i + batch_size])
                
                for batch_num, batch_to_process in enumerate(batches, 1):
                    current_status = await UnifiedAccountsDB.get_sender_setting(user_id, phone, 'status')
                    if not current_status or current_status != 'started':
                        break 

                    success_count, error_count, skip_count = 0, 0, 0

                    for chat_id in batch_to_process:
                        try:
                            messages = await asyncio.wait_for(client.get_messages(chat_id, limit=100), timeout=30.0)
                            messages_since_own_message = 0
                            found_own_message_in_limit = False
                            if messages:
                                for msg in messages:
                                    if msg.sender_id == me_id:
                                        found_own_message_in_limit = True
                                        break
                                    messages_since_own_message += 1
                            
                            if found_own_message_in_limit and messages_since_own_message < ACTIVITY_THRESHOLD:
                                skip_count += 1
                                continue
                        except asyncio.TimeoutError: # Таймаут при получении сообщений
                            error_count += 1
                            continue
                        except Exception as e:
                            error_count += 1
                            continue

                        # Проверяем статус ещё раз перед отправкой
                        current_status = await UnifiedAccountsDB.get_sender_setting(user_id, phone, 'status')
                        if not current_status or current_status != 'started':
                            break

                        # Выбираем текст для отправки
                        texts = self.get_active_texts(settings)
                        if not texts:
                            logging.error(f"[{phone}] Нет активных текстов для отправки!")
                            break

                        if settings.get('mode') == 'alternately':
                            # В режиме "поочередно" используем индекс для выбора текста
                            text_index = (success_count + error_count) % len(texts)
                            text_to_send = texts[text_index]
                        else:
                            # В режиме "случайно" выбираем случайный текст
                            text_to_send = random.choice(texts)

                        try:
                            await client.send_message(chat_id, text_to_send)
                            success_count += 1
                        except FloodWaitError as e:
                            logging.warning(f"[{phone}] FloodWaitError: {e.seconds} секунд ожидания.")
                            await send_report(f"⚠️ **{phone}**: Ограничение Telegram. Ожидание {e.seconds} секунд...")
                            await asyncio.sleep(e.seconds)
                            # После ожидания пробуем снова отправить в этот же чат
                            try:
                                await client.send_message(chat_id, text_to_send)
                                success_count += 1
                            except Exception as e2:
                                logging.error(f"[{phone}] Повторная ошибка отправки: {e2}")
                                error_count += 1
                        except (AuthKeyUnregisteredError, SessionRevokedError, PhoneCodeInvalidError, PhoneNumberBannedError) as e:
                            logging.critical(f"[{phone}] Критическая ошибка аккаунта: {e}")
                            await send_report(f"🚫 **{phone}**: Критическая ошибка аккаунта: {e}")
                            await UnifiedAccountsDB.update_sender_setting(user_id, phone, 'status', 'stopped')
                            return
                        except (ChatWriteForbiddenError, ChannelPrivateError, UserBannedInChannelError, ChatAdminRequiredError) as e:
                            logging.warning(f"[{phone}] Ошибка доступа к чату {chat_id}: {e}")
                            error_count += 1
                        except Exception as e:
                            logging.error(f"[{phone}] Неизвестная ошибка отправки в {chat_id}: {e}")
                            error_count += 1

                        delay = settings.get('delay', 10)
                        if settings.get('smart_delay'):
                            delay = random.randint(6, 12)
                        await asyncio.sleep(delay)

                    # Обновляем общую статистику цикла
                    cycle_total_success += success_count
                    cycle_total_error += error_count
                    cycle_total_skip += skip_count
                    
                    report = f"📊 **{phone}** (Цикл #{cycle_number} | Диапазон {batch_num}/{len(batches)}): Завершён.\n✔️ Успешно: {success_count} | ❌ Ошибки: {error_count} | ⏭️ Пропущено: {skip_count}"
                    await send_report(report)
                    
                    if batch_num < len(batches):
                        interval = settings.get('interval', 60)
                        logging.info(f"[{phone}] Пауза на {interval} минут после диапазона.")
                        await send_report(f"⏳ **{phone}**: Пауза на {interval} мин. до следующего диапазона.")
                        await asyncio.sleep(interval * 60)

                current_status_after = await UnifiedAccountsDB.get_sender_setting(user_id, phone, 'status')
                if not current_status_after or current_status_after != 'started':
                    break

                logging.info(f"[{phone}] Цикл #{cycle_number} полностью завершен.")
                final_cycle_report = (
                    f"✅ **{phone}**: Цикл #{cycle_number} завершён.\n\n"
                    f"<b>Итоги цикла:</b>\n"
                    f"✔️ Отправлено: {cycle_total_success}\n"
                    f"❌ Ошибки: {cycle_total_error}\n"
                    f"⏭️ Пропущено: {cycle_total_skip}\n\n"
                    f"Начинаю следующий цикл..."
                )
                await send_report(final_cycle_report)
                cycle_number += 1
                # Удаляем лишнюю паузу в конце цикла. Пауза теперь только МЕЖДУ диапазонами.
                # interval = settings.get('interval', 60)
                # await asyncio.sleep(interval * 60)

        except TelegramForbiddenError:
            logging.warning(f"Невозможно отправить сообщение пользователю {user_id} (бот заблокирован или аккаунт удален). Задача для {phone} будет остановлена.")
            await UnifiedAccountsDB.update_sender_setting(user_id, phone, 'status', 'stopped')

        except Exception as e:
            logging.critical(f"Критическая ошибка в задаче для {phone}: {e}", exc_info=True)
            try:
                await send_report(f"❗️ **{phone}**: Произошла критическая ошибка, задача остановлена. Проверьте логи.")
            except TelegramForbiddenError:
                logging.warning(f"Не удалось отправить финальный отчет пользователю {user_id}, так как он заблокировал бота или удалил аккаунт.")
            await UnifiedAccountsDB.update_sender_setting(user_id, phone, 'status', 'stopped')
        finally:
            if client and client.is_connected():
                await client.disconnect()
            logging.info(f"Задача рассылки для {phone} завершена.")
            
            # Отправляем итоговый отчет и сохраняем его ID
            if report_message_id:
                # Удаляем предыдущий отчет, если он есть
                if previous_final_report_id:
                    try:
                        await self.bot.delete_message(chat_id=user_id, message_id=previous_final_report_id)
                    except Exception:
                        pass
                
                # Отправляем новый итоговый отчет
                final_msg = await self.bot.send_message(user_id, f"📄 Итоговый отчёт по аккаунту <b>{phone}</b> сохранён выше.", parse_mode="HTML")
                await state.update_data(last_final_report_id=final_msg.message_id)
                
                # Обновляем меню настроек, чтобы оно было внизу
                await self.show_sender_settings(user_id, phone, state, message_to_edit=None)

    async def chat_count_all(self, callback: types.CallbackQuery, state: FSMContext):
        """Устанавливает параметр chat_count = -1 (все чаты из кэша)."""
        phone = callback.data.split("_")[-1]
        user_id = callback.from_user.id
        await self.update_account_setting(user_id, phone, 'chat_count', -1)

        await state.clear()
        await state.update_data(selected_phone=phone)

        await self.bot.edit_message_text(
            "✅ Число чатов установлено: <b>ВСЕ</b>",
            chat_id=user_id,
            message_id=callback.message.message_id,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=f"back_to_sender_{phone}")]]),
            parse_mode="HTML"
        )
        await callback.answer()

    async def _delete_messages_by_type(self, user_id: int, state: FSMContext, message_type: str):
        """Удаляет все сообщения заданного типа, отслеживаемые в состоянии."""
        data = await state.get_data()
        message_ids = data.get(f"message_ids_{message_type}", [])
        if not message_ids:
            return

        logging.info(f"Удаление {len(message_ids)} сообщений типа '{message_type}' для пользователя {user_id}")
        for msg_id in message_ids:
            try:
                await self.bot.delete_message(chat_id=user_id, message_id=msg_id)
            except Exception:
                pass
        await state.update_data({f"message_ids_{message_type}": []})

    async def get_user_client_from_unified(self, user_id: int, phone: str) -> Optional[TelegramClient]:
        try:
            account = await UnifiedAccountsDB.get_account_by_phone(phone)
            if not account or not account.session_string:
                logging.error(f"Account {phone} not found or session is empty.")
                return None

            import config
            proxy = self.main_manager.account_manager.proxy_manager.get_telethon_proxy(user_id) if hasattr(self.main_manager, 'account_manager') else None

            client = TelegramClient(
                StringSession(account.session_string),
                config.TELETHON_API_ID,
                config.TELETHON_API_HASH,
                proxy=proxy,
                connection_retries=10,
                retry_delay=2
            )
            
            await client.connect()
            return client
        except Exception as e:
            logging.error(f"Error creating client for {phone}: {e}")
            return None