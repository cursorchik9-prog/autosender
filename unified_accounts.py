import asyncio
import logging
from typing import Optional, List, Dict
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker, declarative_base, mapped_column
from sqlalchemy import Integer, String, Text, Boolean, select, update, delete, Float, ForeignKey
import aiosqlite
import json

# Единая база данных для всех аккаунтов
DATABASE_URL = "sqlite+aiosqlite:///unified_accounts.db"
Base = declarative_base()

class UnifiedAccount(Base):
    """Единая модель аккаунта для всех ботов"""
    __tablename__ = "unified_accounts"

    id = mapped_column(Integer, primary_key=True)
    user_id = mapped_column(Integer, nullable=False)  # ID пользователя бота
    phone = mapped_column(String, nullable=False, unique=True)  # Номер телефона
    session_string = mapped_column(Text, nullable=True)  # Сессия Telethon
    telegram_id = mapped_column(Integer, nullable=True)  # ID в Telegram
    username = mapped_column(String, nullable=True)  # Username в Telegram
    is_active = mapped_column(Boolean, default=True)  # Активен ли аккаунт

    # Настройки для разных ботов можно добавить позже
    # blacklist_settings = mapped_column(Text, nullable=True)  # JSON настройки
    # sender_settings = mapped_column(Text, nullable=True)     # JSON настройки

class AutoSenderSettings(Base):
    """Настройки для модуля Auto Sender"""
    __tablename__ = 'auto_sender_settings'

    id = mapped_column(Integer, primary_key=True)
    phone = mapped_column(String, ForeignKey('unified_accounts.phone', ondelete='CASCADE'), nullable=False, unique=True)
    user_id = mapped_column(Integer, nullable=False)

    chat_count = mapped_column(Integer, default=5)
    batch_percent = mapped_column(Float, default=30.0)
    interval = mapped_column(Integer, default=1)
    text_1 = mapped_column(Text, nullable=True)
    text_2 = mapped_column(Text, nullable=True)
    text_3 = mapped_column(Text, nullable=True)
    text_4 = mapped_column(Text, nullable=True)
    text_5 = mapped_column(Text, nullable=True)
    delay = mapped_column(Integer, default=6)
    smart_delay = mapped_column(Boolean, default=False)
    mode = mapped_column(String, default='alternately')
    status = mapped_column(String, default='stopped')
    chat_list_json = mapped_column(Text, nullable=True) # JSON со списком ID чатов

class AutoAnswerSettings(Base):
    """Настройки для модуля Auto Answer"""
    __tablename__ = 'auto_answer_settings'

    id = mapped_column(Integer, primary_key=True)
    phone = mapped_column(String, ForeignKey('unified_accounts.phone', ondelete='CASCADE'), nullable=False, unique=True)
    user_id = mapped_column(Integer, nullable=False)

    file_id = mapped_column(Text, nullable=True) # file_id голосового сообщения
    delay_minutes = mapped_column(Integer, default=5) # Задержка в минутах
    status = mapped_column(String, default='stopped') # 'active' или 'stopped'

# Создаем движок и сессию
engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

class UnifiedAccountsDB:
    """Менеджер единой базы данных аккаунтов"""

    @staticmethod
    async def init_database():
        """Инициализация базы данных"""
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logging.info("✅ Единая база данных аккаунтов инициализирована")

    @staticmethod
    async def add_account(user_id: int, phone: str, session_string: str, telegram_id: int = None, username: str = None) -> bool:
        """Добавление нового аккаунта"""
        try:
            async with AsyncSessionLocal() as session:
                # Проверяем, нет ли уже такого номера
                existing = await session.execute(
                    select(UnifiedAccount).where(UnifiedAccount.phone == phone)
                )
                if existing.scalar_one_or_none():
                    logging.warning(f"Аккаунт {phone} уже существует")
                    return False

                account = UnifiedAccount(
                    user_id=user_id,
                    phone=phone,
                    session_string=session_string,
                    telegram_id=telegram_id,
                    username=username
                )
                session.add(account)
                await session.commit()
                logging.info(f"✅ Аккаунт {phone} добавлен для пользователя {user_id}")
                return True
        except Exception as e:
            logging.error(f"Ошибка добавления аккаунта {phone}: {e}")
            return False

    @staticmethod
    async def get_user_accounts(user_id: int) -> List[UnifiedAccount]:
        """Получение всех аккаунтов пользователя"""
        try:
            async with AsyncSessionLocal() as session:
                result = await session.execute(
                    select(UnifiedAccount).where(UnifiedAccount.user_id == user_id)
                )
                return result.scalars().all()
        except Exception as e:
            logging.error(f"Ошибка получения аккаунтов пользователя {user_id}: {e}")
            return []

    @staticmethod
    async def get_account_by_phone(phone: str) -> Optional[UnifiedAccount]:
        """Получение аккаунта по номеру телефона"""
        try:
            async with AsyncSessionLocal() as session:
                result = await session.execute(
                    select(UnifiedAccount).where(UnifiedAccount.phone == phone)
                )
                return result.scalar_one_or_none()
        except Exception as e:
            logging.error(f"Ошибка получения аккаунта {phone}: {e}")
            return None

    @staticmethod
    async def get_account_by_id(account_id: int) -> Optional[UnifiedAccount]:
        """Получение аккаунта по ID"""
        try:
            async with AsyncSessionLocal() as session:
                result = await session.execute(
                    select(UnifiedAccount).where(UnifiedAccount.id == account_id)
                )
                return result.scalar_one_or_none()
        except Exception as e:
            logging.error(f"Ошибка получения аккаунта ID {account_id}: {e}")
            return None

    @staticmethod
    async def update_account_session(phone: str, session_string: str) -> bool:
        """Обновление сессии аккаунта"""
        try:
            async with AsyncSessionLocal() as session:
                await session.execute(
                    update(UnifiedAccount)
                    .where(UnifiedAccount.phone == phone)
                    .values(session_string=session_string)
                )
                await session.commit()
                return True
        except Exception as e:
            logging.error(f"Ошибка обновления сессии {phone}: {e}")
            return False

    @staticmethod
    async def delete_account(account_id: int) -> bool:
        """Удаление аккаунта по ID"""
        try:
            async with AsyncSessionLocal() as session:
                # Сначала получаем номер для логирования
                account = await session.execute(
                    select(UnifiedAccount).where(UnifiedAccount.id == account_id)
                )
                account_obj = account.scalar_one_or_none()

                if not account_obj:
                    logging.warning(f"Аккаунт ID {account_id} не найден")
                    return False

                phone = account_obj.phone

                await session.execute(
                    delete(UnifiedAccount).where(UnifiedAccount.id == account_id)
                )
                await session.commit()
                logging.info(f"✅ Аккаунт {phone} (ID: {account_id}) удален")
                return True
        except Exception as e:
            logging.error(f"Ошибка удаления аккаунта ID {account_id}: {e}")
            return False

    @staticmethod
    async def delete_account_by_phone(phone: str) -> bool:
        """Удаление аккаунта по номеру телефона"""
        try:
            async with AsyncSessionLocal() as session:
                await session.execute(
                    delete(UnifiedAccount).where(UnifiedAccount.phone == phone)
                )
                await session.commit()
                logging.info(f"✅ Аккаунт {phone} удален")
                return True
        except Exception as e:
            logging.error(f"Ошибка удаления аккаунта {phone}: {e}")
            return False

    @staticmethod
    async def set_account_active(phone: str, is_active: bool) -> bool:
        """Установка статуса активности аккаунта"""
        try:
            async with AsyncSessionLocal() as session:
                await session.execute(
                    update(UnifiedAccount)
                    .where(UnifiedAccount.phone == phone)
                    .values(is_active=is_active)
                )
                await session.commit()
                return True
        except Exception as e:
            logging.error(f"Ошибка изменения статуса {phone}: {e}")
            return False

    @staticmethod
    async def get_or_create_sender_settings(user_id: int, phone: str) -> Dict:
        """Получает или создает настройки для Auto Sender"""
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(AutoSenderSettings).where(AutoSenderSettings.phone == phone)
            )
            settings = result.scalar_one_or_none()

            if settings:
                return {c.name: getattr(settings, c.name) for c in settings.__table__.columns}

            # Если настроек нет, создаем по умолчанию
            new_settings = AutoSenderSettings(user_id=user_id, phone=phone)
            session.add(new_settings)
            await session.commit()
            await session.refresh(new_settings)
            logging.info(f"Созданы настройки по умолчанию для {phone}")
            return {c.name: getattr(new_settings, c.name) for c in new_settings.__table__.columns}

    @staticmethod
    async def update_sender_setting(user_id: int, phone: str, setting: str, value) -> bool:
        """Обновляет одну настройку для Auto Sender"""
        async with AsyncSessionLocal() as session:
            try:
                await session.execute(
                    update(AutoSenderSettings)
                    .where(AutoSenderSettings.phone == phone, AutoSenderSettings.user_id == user_id)
                    .values(**{setting: value})
                )
                await session.commit()
                return True
            except Exception as e:
                logging.error(f"Ошибка обновления настройки {setting} для {phone}: {e}")
                return False

    @staticmethod
    async def get_sender_setting(user_id: int, phone: str, setting_name: str):
        """Получает значение одной конкретной настройки для Auto Sender."""
        async with AsyncSessionLocal() as session:
            try:
                # Проверяем, что запрашиваемая колонка существует в модели
                if not hasattr(AutoSenderSettings, setting_name):
                    logging.warning(f"Попытка получить несуществующую настройку '{setting_name}' для {phone}")
                    return None

                stmt = select(getattr(AutoSenderSettings, setting_name)).where(
                    AutoSenderSettings.phone == phone,
                    AutoSenderSettings.user_id == user_id
                )
                result = await session.execute(stmt)
                return result.scalar_one_or_none()
            except Exception as e:
                logging.error(f"Ошибка получения настройки {setting_name} для {phone}: {e}")
                return None

    @staticmethod
    async def get_all_started_sender_settings() -> List[Dict]:
        """Возвращает все настройки автоответчика со статусом 'started'."""
        async with AsyncSessionLocal() as session:
            try:
                result = await session.execute(
                    select(AutoSenderSettings).where(AutoSenderSettings.status == 'started')
                )
                settings_list = result.scalars().all()
                return [{c.name: getattr(s, c.name) for c in s.__table__.columns} for s in settings_list]
            except Exception as e:
                logging.error(f"Ошибка получения запущенных рассылок: {e}")
                return []

    @staticmethod
    async def get_or_create_answer_settings(user_id: int, phone: str) -> Dict:
        """Получает или создает настройки для Auto Answer"""
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(AutoAnswerSettings).where(AutoAnswerSettings.phone == phone)
            )
            settings = result.scalar_one_or_none()

            if settings:
                return {c.name: getattr(settings, c.name) for c in settings.__table__.columns}

            # Если настроек нет, создаем по умолчанию
            new_settings = AutoAnswerSettings(user_id=user_id, phone=phone)
            session.add(new_settings)
            await session.commit()
            await session.refresh(new_settings)
            logging.info(f"Созданы настройки автоответчика по умолчанию для {phone}")
            return {c.name: getattr(new_settings, c.name) for c in new_settings.__table__.columns}

    @staticmethod
    async def update_answer_setting(user_id: int, phone: str, setting: str, value) -> bool:
        """Обновляет одну настройку для Auto Answer"""
        async with AsyncSessionLocal() as session:
            try:
                await session.execute(
                    update(AutoAnswerSettings)
                    .where(AutoAnswerSettings.phone == phone, AutoAnswerSettings.user_id == user_id)
                    .values(**{setting: value})
                )
                await session.commit()
                return True
            except Exception as e:
                logging.error(f"Ошибка обновления настройки автоответчика {setting} для {phone}: {e}")
                return False

    @staticmethod
    async def get_all_started_answer_settings() -> List[Dict]:
        """Возвращает все настройки автоответчика со статусом 'active'."""
        async with AsyncSessionLocal() as session:
            try:
                result = await session.execute(
                    select(AutoAnswerSettings).where(AutoAnswerSettings.status == 'active')
                )
                settings_list = result.scalars().all()
                return [{c.name: getattr(s, c.name) for c in s.__table__.columns} for s in settings_list]
            except Exception as e:
                logging.error(f"Ошибка получения активных настроек автоответчика: {e}")
                return []



# Функция для инициализации при запуске
async def init_unified_db():
    """Инициализация единой базы данных"""
    await UnifiedAccountsDB.init_database()

if __name__ == "__main__":
    asyncio.run(init_unified_db())
