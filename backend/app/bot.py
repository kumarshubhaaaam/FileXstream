"""Aiogram bot: /start launcher, persistent Menu Button, link hand-off into the Mini App."""
import logging
import re
from urllib.parse import quote

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp,
                           Message, WebAppInfo)

from .config import settings

log = logging.getLogger("filexstrem.bot")
dp = Dispatcher()
_bot: Bot | None = None

URL_RE = re.compile(r"https?://\S+", re.I)


def get_bot() -> Bot:
    global _bot
    if _bot is None:
        _bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    return _bot


def webapp_url(link: str | None = None) -> str:
    base = settings.public_url
    return f"{base}/?u={quote(link, safe='')}" if link else f"{base}/"


def launch_keyboard(link: str | None = None) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Launch File XStream", web_app=WebAppInfo(url=webapp_url(link)))
    ]])


async def configure_menu_button(bot: Bot) -> None:
    """Persistent button beside the message field (setChatMenuButton + MenuButtonWebApp)."""
    await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
        text=settings.menu_button_text, web_app=WebAppInfo(url=webapp_url())))
    await bot.set_my_commands([
        BotCommand(command="start", description="Launch File XStream"),
        BotCommand(command="help", description="How it works"),
    ])
    log.info("Menu button configured -> %s", webapp_url())


@dp.message(CommandStart())
async def on_start(message: Message) -> None:
    name = message.from_user.first_name if message.from_user else "there"
    await message.answer(
        f"<b>File XStream</b>\n\nWelcome, {name}. Paste a video link and watch it right here in Telegram. "
        "Tap <b>Open XStream</b> beside the message field any time.",
        reply_markup=launch_keyboard(),
    )


@dp.message(Command("help"))
async def on_help(message: Message) -> None:
    await message.answer(
        "Supported: direct MP4 / WebM, HLS (.m3u8), MPEG-DASH (.mpd), SaveFiles, Mega, YouTube and Vimeo.\n"
        "Send me a link and I'll open it in the player.",
        reply_markup=launch_keyboard(),
    )


@dp.message(F.text.regexp(URL_RE))
async def on_link(message: Message) -> None:
    m = URL_RE.search(message.text or "")
    if not m:
        return
    await message.answer("Ready to play.", reply_markup=launch_keyboard(m.group(0)))
