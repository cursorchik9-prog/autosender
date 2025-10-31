import asyncio
import logging
import warnings
from typing import Optional

warnings.filterwarnings("ignore", message="TgCrypto is missing!")
warnings.filterwarnings("ignore", category=UserWarning, module="pyrogram")

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage

import config

# Импортируем нужные классы
from unified_accounts import UnifiedAccountsDB
from auto_sender_bot_module import AutoSenderBotManager
from unified_account_manager import UnifiedAccountManager

logging.basicConfig(level=logging.INFO)

class BotManager:
    def __init__(self):
        self.bot = Bot(token=config.BOT_TOKEN)
        self.dp = Dispatcher(storage=MemoryStorage())

        self.blacklist_bot = None
        # Инициализируем менеджеры сразу
        self.sender_bot = AutoSenderBotManager(self.bot, self.dp, self)
        self.chatjoiner_bot = None
        self.account_manager = UnifiedAccountManager(self.bot, self.dp, self)

        self.register_handlers()

    def register_handlers(self):
        self.dp.message(Command("start"))(self.start_handler)
        self.dp.message(Command("menu"))(self.menu_handler)
        self.dp.callback_query(F.data == "back_to_accounts")(self.back_to_accounts)

    async def start_handler(self, message: types.Message, state: FSMContext):
        await self.account_manager.show_accounts_menu(message, state)

    async def menu_handler(self, message: types.Message, state: FSMContext):
        await self.account_manager.show_accounts_menu(message, state)

    async def back_to_accounts(self, callback: types.CallbackQuery, state: FSMContext):
        await self.account_manager.show_accounts_menu(callback, state)
        await callback.answer()

    async def restart_interrupted_tasks(self):
        """Перезапускает задачи, которые были прерваны перезапуском бота."""
        logging.info("Проверка на наличие прерванных задач...")
        started_tasks = await UnifiedAccountsDB.get_all_started_sender_settings()

        if not started_tasks:
            logging.info("Не найдено прерванных задач для перезапуска.")
            return

        # Пустой state и message для перезапуска
        state = self.dp.fsm.resolve_context(self.bot, user_id=0, chat_id=0)
        message_mock = types.Message(message_id=0, date=0, chat=types.Chat(id=0, type="private"))

        for task_settings in started_tasks:
            user_id = task_settings['user_id']
            phone = task_settings['phone']
            logging.info(f"Перезапуск рассылки для аккаунта {phone} (пользователь {user_id})...")
            try:
                # Мы создаем "пустышки" для state и message, так как они нужны для
                # консистентности вызова, но в данном случае не несут полезной нагрузки.
                # AutoSenderBotManager сам достанет все нужные настройки из БД.
                key = f"{user_id}_{phone}"
                task = asyncio.create_task(self.sender_bot.send_messages_task(user_id, phone, message_mock, state))
                self.sender_bot.send_tasks[key] = task
                task.add_done_callback(lambda t, key=key: self.sender_bot.send_tasks.pop(key, None))
            except Exception as e:
                logging.error(f"Не удалось перезапустить задачу для {phone}: {e}")
                # Сбрасываем статус в БД, чтобы не пытаться перезапустить снова
                await UnifiedAccountsDB.update_sender_setting(user_id, phone, 'status', 'stopped')

    async def start_polling(self):
        from unified_accounts import init_unified_db
        await init_unified_db()

        # Перезапускаем прерванные задачи
        await self.restart_interrupted_tasks()

        await self.dp.start_polling(self.bot)

async def main():
    bot_manager = BotManager()
    await bot_manager.start_polling()

if __name__ == "__main__":
    asyncio.run(main())
