import asyncio
import config
from aiogram import Bot, Dispatcher, F, types
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.fsm.storage.memory import MemoryStorage
from auto_sender_bot_module import AutoSenderBotManager
from unified_account_manager import UnifiedAccountManager
from unified_accounts import init_unified_db


class AutoSenderOnlyManager:
    def __init__(self):
        self.bot = Bot(token=config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        self.dp = Dispatcher(storage=MemoryStorage())
        self.account_manager = UnifiedAccountManager(self.bot, self.dp, self)
        self.sender_manager = AutoSenderBotManager(self.bot, self.dp, self)
        # Атрибуты, которые ожидают подмодули
        self.sender_bot = self.sender_manager
        self.blacklist_bot = None
        self.chatjoiner_bot = None
        self.answer_bot = None
        self.dp.message(Command("start"))(self.start_cmd)
        self.dp.message(Command("menu"))(self.start_cmd)
        self.dp.callback_query(F.data == "back_to_accounts")(self.back_to_accounts)

    async def start_cmd(self, message: types.Message, state):
        await self.account_manager.show_accounts_menu(message, state)

    async def back_to_accounts(self, callback: types.CallbackQuery, state):
        await self.account_manager.show_accounts_menu(callback, state)
        await callback.answer()

    async def start(self):
        await init_unified_db()
        await self.dp.start_polling(self.bot)


async def main():
    manager = AutoSenderOnlyManager()
    await manager.start()


if __name__ == "__main__":
    asyncio.run(main()) 