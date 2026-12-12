"""Bonus Telegram bot wired directly into the Django ORM (/search, /new, 4K & UZ alerts, weekly digest)."""

from __future__ import annotations

import asyncio
import html
import logging
from datetime import timedelta

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from catalog.models import DiscRelease, Movie, Rating, ReleaseDate, StreamingAvailability
from tgbot.models import TelegramAlert, TelegramSubscriber

logger = logging.getLogger(__name__)


class AlertToggleCB(CallbackData, prefix="tga"):
    tmdb_id: int
    kind: str  # 4k_disc | streaming


@sync_to_async
def _search_local_movies(query: str) -> list[dict]:
    qs = (
        Movie.objects.filter(
            Q(english_title__icontains=query)
            | Q(original_title__icontains=query)
            | Q(russian_title__icontains=query)
        )
        .prefetch_related("ratings", "disc_releases", "streaming_options")
        .order_by("-popularity")[:5]
    )
    out = []
    for m in qs:
        rmap = m.latest_ratings()
        out.append(
            {
                "tmdb_id": m.tmdb_id,
                "title": m.english_title,
                "ru_title": m.russian_title,
                "year": m.year,
                "poster_url": m.poster_url,
                "imdb": rmap[Rating.Source.IMDB].raw_value if Rating.Source.IMDB in rmap else "N/A",
                "rt": rmap[Rating.Source.RT_CRITICS].raw_value if Rating.Source.RT_CRITICS in rmap else "N/A",
                "kp": rmap[Rating.Source.KINOPOISK].raw_value if Rating.Source.KINOPOISK in rmap else "N/A",
                "has_4k": m.disc_releases.filter(format=DiscRelease.Format.UHD_4K).exists(),
                "streaming_uz": list(
                    m.streaming_options.filter(country="UZ").values_list("provider_name", flat=True)[:4]
                ),
            }
        )
    return out


@sync_to_async
def _weekly_new_releases() -> list[dict]:
    cutoff = timezone.now().date() - timedelta(days=30)
    qs = (
        Movie.objects.filter(
            Q(release_dates__date__gte=cutoff) | Q(disc_releases__release_date__gte=cutoff)
        )
        .distinct()
        .order_by("-popularity")[:10]
    )
    if not qs:
        qs = Movie.objects.order_by("-popularity")[:10]
    return [{"tmdb_id": m.tmdb_id, "title": m.english_title, "year": m.year} for m in qs]


@sync_to_async
def _toggle_alert(chat_id: int, tmdb_id: int, kind: str) -> tuple[bool, str]:
    movie = Movie.objects.get(tmdb_id=tmdb_id)
    alert, created = TelegramAlert.objects.get_or_create(
        chat_id=chat_id,
        movie=movie,
        alert_type=kind,
        country="UZ",
        defaults={"is_active": True},
    )
    if not created:
        alert.is_active = not alert.is_active
        alert.save(update_fields=["is_active"])
    return alert.is_active, movie.english_title


@sync_to_async
def _register_subscriber(chat_id: int, username: str) -> None:
    TelegramSubscriber.objects.update_or_create(
        chat_id=chat_id, defaults={"username": username or "", "weekly_digest": True}
    )


def _build_router() -> Router:
    router = Router(name="kino_tgbot")

    @router.message(CommandStart())
    async def on_start(message: Message) -> None:
        if message.from_user:
            await _register_subscriber(message.chat.id, message.from_user.username or "")
        await message.answer(
            "🎬 <b>Kino Bot</b>\n\n"
            "• <code>/search &lt;title&gt;</code> — movie card with poster & ratings\n"
            "• <code>/new</code> — recent theatrical & disc releases\n"
            "• Use buttons under a movie to subscribe for 4K disc or UZ streaming alerts!"
        )

    @router.message(Command("search"))
    async def on_search(message: Message, command: CommandObject) -> None:
        query = (command.args or "").strip()
        if not query:
            await message.answer("Usage: <code>/search Interstellar</code>")
            return
        hits = await _search_local_movies(query)
        if not hits:
            await message.answer("😕 Not found in local Kino catalogue.")
            return

        mv = hits[0]
        title = html.escape(mv["title"])
        ru = f" / {html.escape(mv['ru_title'])}" if mv["ru_title"] else ""
        st_str = ", ".join(mv["streaming_uz"]) if mv["streaming_uz"] else "not yet in UZ"
        caption = (
            f"🎬 <b>{title}{ru}</b> ({mv['year'] or 'TBA'})\n\n"
            f"⭐ <b>IMDb:</b> {mv['imdb']} | <b>RT:</b> {mv['rt']} | <b>KP:</b> {mv['kp']}\n"
            f"💿 <b>4K UHD:</b> {'✅ Yes' if mv['has_4k'] else '⏳ Not yet'}\n"
            f"📺 <b>Streaming (UZ):</b> {html.escape(st_str)} <i>(via JustWatch)</i>"
        )
        kb = InlineKeyboardBuilder()
        kb.button(
            text="🔔 Notify 4K Disc",
            callback_data=AlertToggleCB(tmdb_id=mv["tmdb_id"], kind=TelegramAlert.AlertType.DISC_4K),
        )
        kb.button(
            text="🔔 Notify UZ Streaming",
            callback_data=AlertToggleCB(tmdb_id=mv["tmdb_id"], kind=TelegramAlert.AlertType.STREAMING),
        )
        kb.button(
            text="🌐 Open on Kino",
            url=f"{settings.SITE_BASE_URL.rstrip('/')}/movie/{mv['tmdb_id']}/",
        )
        kb.adjust(2, 1)

        if mv["poster_url"].startswith("http"):
            await message.answer_photo(mv["poster_url"], caption=caption, reply_markup=kb.as_markup())
        else:
            await message.answer(caption, reply_markup=kb.as_markup())

    @router.message(Command("new"))
    async def on_new(message: Message) -> None:
        items = await _weekly_new_releases()
        lines = ["🆕 <b>Recent & Notable Releases:</b>\n"]
        for i, item in enumerate(items, 1):
            lines.append(f"{i}. <b>{html.escape(item['title'])}</b> ({item['year'] or 'TBA'})")
        await message.answer("\n".join(lines))

    @router.callback_query(AlertToggleCB.filter())
    async def on_alert(callback: CallbackQuery, callback_data: AlertToggleCB) -> None:
        active, title = await _toggle_alert(
            callback.message.chat.id if callback.message else callback.from_user.id,
            callback_data.tmdb_id,
            callback_data.kind,
        )
        status_txt = "subscribed" if active else "unsubscribed"
        await callback.answer(f"{title}: {status_txt}", show_alert=True)

    return router


class Command(BaseCommand):
    help = "Run the bonus Kino Telegram bot connected to Django's shared SQLite database."

    def handle(self, *args, **options) -> None:
        token = settings.TELEGRAM_BOT_TOKEN
        if not token:
            self.stderr.write(self.style.ERROR("TELEGRAM_BOT_TOKEN is not configured in .env"))
            return

        async def _run() -> None:
            bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
            dp = Dispatcher()
            dp.include_router(_build_router())
            logger.info("Starting Kino Django Telegram Bot...")
            try:
                await dp.start_polling(bot)
            finally:
                await bot.session.close()

        asyncio.run(_run())
