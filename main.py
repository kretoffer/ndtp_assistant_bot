import asyncio
import logging
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import load_config
from database import get_db_connection, init_db, close_db_connection
from handlers import (
    start_router,
    schedule_router,
    search_router,
    admin_router,
    subscriptions_router,
    group_managment_router,
    group_settings_router,
    districts_router,
    broadcast_router,
    errors_router,
    voice_router,
    dists_router,
)

from parser import init_parser, parse_and_compare
from parser.districts_info_parser import parse_and_compare_districts
from parser.distance_parser import init_distance_parser, parse_and_save_distance
from parser.http import close_session
from tools.search_cache import setup as setup_search_cache, cleanup_expired
from tools.feed_reminder import check_and_send_reminders
from logger import setup_logging

logger = logging.getLogger(__name__)


async def on_startup(dispatcher: Dispatcher):
    get_db_connection(dispatcher["config"].db_path)
    init_db(topic_names=dispatcher["config"].TOPIC_NAMES, group_settings=dispatcher["config"].GROUP_SETTINGS)
    setup_search_cache(dispatcher["config"].search_cache_ttl)
    await init_parser(
        dispatcher["config"].old_data_path,
        dispatcher["config"].districts_data_path,
        dispatcher["config"].dopusheni_data_path,
        dispatcher["config"].spiski_data_path,
        dispatcher["config"].districts_info_path
    )
    if not init_distance_parser(dispatcher["config"].dists_data_path):
        asyncio.ensure_future(parse_and_save_distance())


async def on_shutdown(dispatcher: Dispatcher):
    scheduler = dispatcher.get("scheduler")
    if scheduler is not None:
        scheduler.shutdown(wait=False)
    await close_session()
    close_db_connection()


async def main():
    config = load_config()
    setup_logging(config.log_path)

    storage = MemoryStorage()

    bot = Bot(token=config.token)
    dp = Dispatcher(storage=storage, config=config)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    dp.include_router(start_router)
    dp.include_router(schedule_router)
    dp.include_router(search_router)
    dp.include_router(admin_router)
    dp.include_router(subscriptions_router)
    dp.include_router(group_managment_router)
    dp.include_router(group_settings_router)
    dp.include_router(districts_router)
    dp.include_router(broadcast_router)
    dp.include_router(dists_router)
    dp.include_router(errors_router)
    dp.include_router(voice_router)

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        parse_and_compare, "interval", args=(bot,), seconds=config.parsing_interval
    )
    scheduler.add_job(
        parse_and_compare_districts, "interval", args=(bot,), seconds=config.districts_parsing_interval
    )
    scheduler.add_job(
        cleanup_expired, "interval", seconds=config.search_cache_cleanup_interval
    )
    scheduler.add_job(
        parse_and_save_distance, "interval", seconds=config.distance_parsing_interval
    )
    scheduler.add_job(
        check_and_send_reminders, "cron", args=(bot,), hour=12
    )
    scheduler.start()
    dp["scheduler"] = scheduler

    await bot.delete_webhook(drop_pending_updates=False)

    try:
        await dp.start_polling(bot)
    except Exception:
        logger.exception("Dispatcher polling crashed")


if __name__ == "__main__":
    asyncio.run(main())
