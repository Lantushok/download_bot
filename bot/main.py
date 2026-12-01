"""Telegram bot: search torrents through Prowlarr and download them with Transmission."""

from __future__ import annotations

import html
import logging
from dataclasses import dataclass, field
from functools import wraps

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .config import Config
from .downloads import Plex, Transmission, Watchlist
from .prowlarr import Prowlarr, ProwlarrError
from .releases import Query, Release, filter_quality, human_size, parse_query, quality_label, target_dir

log = logging.getLogger("download_bot")

HELP = (
    "Напишіть назву фільму чи серіалу англійською, і я пошукаю на трекерах.\n\n"
    "<b>Приклади</b>\n"
    "<code>Dune Part Two</code> — фільм, спочатку 4K, потім 1080p\n"
    "<code>Dune Part Two 1080p</code> — лише 1080p\n"
    "<code>The Boys S05</code> — увесь 5 сезон (спершу цілі сезони)\n"
    "<code>The Boys S05E03 4k</code> — одна серія в 4K\n"
    "<code>Severance season 2</code> — теж працює\n\n"
    "Натисніть номер під результатом, і завантаження піде в Transmission, "
    "а файли ляжуть у папку Plex. Коли завершиться, я напишу.\n\n"
    "/status — що зараз качається"
)

QUALITY_BUTTONS = [(2160, "4K"), (1080, "1080p"), (720, "720p"), (0, "Усі")]


@dataclass
class SearchSession:
    query: Query
    results: list[Release]
    quality: int = 0
    page: int = 0
    shown: list[Release] = field(default_factory=list)


# ---------------------------------------------------------------- helpers


def cfg(ctx: ContextTypes.DEFAULT_TYPE) -> Config:
    return ctx.application.bot_data["config"]


def only_allowed(handler):
    @wraps(handler)
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        allowed = cfg(ctx).allowed_user_ids
        if user is None or user.id not in allowed:
            uid = user.id if user else "?"
            log.warning("denied user %s", uid)
            if update.callback_query:
                await update.callback_query.answer("Немає доступу", show_alert=True)
            elif update.effective_message:
                await update.effective_message.reply_text(
                    f"Немає доступу. Ваш Telegram ID: {uid}\n"
                    "Додайте його в ALLOWED_USER_IDS у файлі .env на Pi."
                )
            return
        return await handler(update, ctx)

    return wrapper


def release_line(n: int, rel: Release) -> str:
    tags = [quality_label(rel.resolution)]
    if rel.hdr:
        tags.append(rel.hdr)
    head = " ".join(tags)
    extra = " · ".join(x for x in (rel.source, rel.codec) if x)
    if extra:
        head += f" · {extra}"
    meta = f"{human_size(rel.size)} · 👤 {rel.seeders} · {html.escape(rel.indexer)}"
    if rel.is_pack:
        meta += " · 📦 сезон" if len(rel.seasons) == 1 else " · 📦 кілька сезонів"
    name = rel.title if len(rel.title) <= 90 else rel.title[:87] + "…"
    return f"<b>{n}.</b> {head}\n      {meta}\n      <code>{html.escape(name)}</code>"


def render(sid: int, s: SearchSession, per_page: int) -> tuple[str, InlineKeyboardMarkup]:
    items = filter_quality(s.results, s.quality or None)
    pages = max(1, (len(items) + per_page - 1) // per_page)
    s.page = min(s.page, pages - 1)
    start = s.page * per_page
    s.shown = items[start : start + per_page]

    title = f"🔎 <b>{html.escape(s.query.label())}</b>"
    if not s.shown:
        filt = f" у якості {quality_label(s.quality)}" if s.quality else ""
        body = f"Нічого не знайшов{filt}."
    else:
        body = "\n\n".join(release_line(start + i + 1, r) for i, r in enumerate(s.shown))
        body += f"\n\nСторінка {s.page + 1}/{pages} · всього {len(items)}"

    rows: list[list[InlineKeyboardButton]] = []
    nums = [
        InlineKeyboardButton(f"⬇️ {start + i + 1}", callback_data=f"d:{sid}:{i}")
        for i in range(len(s.shown))
    ]
    rows += [nums[i : i + 4] for i in range(0, len(nums), 4)]
    counts = {q: len(filter_quality(s.results, q or None)) for q, _ in QUALITY_BUTTONS}
    rows.append([
        InlineKeyboardButton(
            ("✓ " if s.quality == q else "") + f"{label} ({counts[q]})", callback_data=f"q:{sid}:{q}"
        )
        for q, label in QUALITY_BUTTONS
    ])
    nav = []
    if s.page > 0:
        nav.append(InlineKeyboardButton("◀️", callback_data=f"p:{sid}:{s.page - 1}"))
    if s.page < pages - 1:
        nav.append(InlineKeyboardButton("▶️", callback_data=f"p:{sid}:{s.page + 1}"))
    if nav:
        rows.append(nav)
    return f"{title}\n\n{body}", InlineKeyboardMarkup(rows)


def sessions(ctx: ContextTypes.DEFAULT_TYPE) -> dict[int, SearchSession]:
    return ctx.user_data.setdefault("sessions", {})


# ---------------------------------------------------------------- handlers


@only_allowed
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(HELP, parse_mode=ParseMode.HTML)


@only_allowed
async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    text = (update.effective_message.text or "").strip()
    if text.startswith("/s "):
        text = text[3:]
    query = parse_query(text)
    if not query.title:
        await update.effective_message.reply_text("Напишіть назву фільму чи серіалу.")
        return

    msg = await update.effective_message.reply_text(
        f"🔎 Шукаю <b>{html.escape(query.search_text())}</b>… (до хвилини)",
        parse_mode=ParseMode.HTML,
    )
    prowlarr: Prowlarr = ctx.application.bot_data["prowlarr"]
    try:
        results = await prowlarr.search(query)
    except ProwlarrError as exc:
        await msg.edit_text(f"⚠️ Помилка пошуку: {exc}")
        return

    store = sessions(ctx)
    sid = ctx.user_data.get("next_sid", 1)
    ctx.user_data["next_sid"] = sid + 1
    store[sid] = SearchSession(query=query, results=results, quality=query.quality or 0)
    for old in sorted(store)[:-10]:  # keep the last 10 searches
        del store[old]

    text, kb = render(sid, store[sid], cfg(ctx).results_per_page)
    await msg.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb, disable_web_page_preview=True)


@only_allowed
async def on_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    cq = update.callback_query
    try:
        action, sid_s, arg_s = (cq.data or "").split(":")
        sid, arg = int(sid_s), int(arg_s)
    except ValueError:
        await cq.answer()
        return
    s = sessions(ctx).get(sid)
    if s is None:
        await cq.answer("Цей пошук застарів, пошукайте ще раз", show_alert=True)
        return

    if action in ("p", "q"):
        if action == "p":
            s.page = arg
        else:
            s.quality, s.page = arg, 0
        text, kb = render(sid, s, cfg(ctx).results_per_page)
        await cq.answer()
        await cq.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb, disable_web_page_preview=True)
        return

    if action == "d":
        if arg >= len(s.shown):
            await cq.answer()
            return
        rel = s.shown[arg]
        await cq.answer("Додаю…")
        await download(update, ctx, s.query, rel)


async def download(update: Update, ctx: ContextTypes.DEFAULT_TYPE, query: Query, rel: Release) -> None:
    c = cfg(ctx)
    chat = update.effective_chat
    folder = target_dir(query, rel, c.movies_dir, c.tv_dir)
    prowlarr: Prowlarr = ctx.application.bot_data["prowlarr"]
    transmission: Transmission = ctx.application.bot_data["transmission"]
    try:
        torrent = await prowlarr.resolve(rel)
        torrent_hash, name = await transmission.add(torrent, folder)
    except Exception as exc:  # noqa: BLE001 - show any failure to the user
        log.exception("add failed")
        await chat.send_message(f"⚠️ Не вдалося додати: {html.escape(str(exc))}", parse_mode=ParseMode.HTML)
        return
    watchlist: Watchlist = ctx.application.bot_data["watchlist"]
    watchlist.add(torrent_hash, chat.id, name or rel.title, folder)
    await chat.send_message(
        f"⬇️ Качаю <b>{html.escape(rel.title)}</b>\n"
        f"{quality_label(rel.resolution)} · {human_size(rel.size)}\n"
        f"📁 <code>{html.escape(folder)}</code>",
        parse_mode=ParseMode.HTML,
    )


STATUS_UA = {
    "downloading": "качається",
    "download pending": "у черзі",
    "stopped": "на паузі",
    "seeding": "роздається",
    "seed pending": "у черзі",
    "check pending": "перевірка",
    "checking": "перевірка",
}


def _status(t) -> str:
    raw = getattr(t.status, "value", t.status)
    return STATUS_UA.get(str(raw), str(raw))


def _eta(seconds: int | None) -> str:
    if seconds is None or seconds < 0:
        return "—"
    h, rem = divmod(int(seconds), 3600)
    m = rem // 60
    return f"{h} год {m} хв" if h else f"{m} хв"


@only_allowed
async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    transmission: Transmission = ctx.application.bot_data["transmission"]
    try:
        torrents = await transmission.torrents()
    except Exception as exc:  # noqa: BLE001
        await update.effective_message.reply_text(f"⚠️ Transmission недоступний: {exc}")
        return
    active = [t for t in torrents if t.percent_done < 1]
    done = len(torrents) - len(active)
    if not active:
        await update.effective_message.reply_text(f"Зараз нічого не качається. Готових торентів: {done}.")
        return
    lines = []
    for t in sorted(active, key=lambda t: t.percent_done, reverse=True)[:15]:
        speed = f"{t.rate_download / 2**20:.1f} MB/s" if t.rate_download else "0 MB/s"
        eta_s = t.eta.total_seconds() if t.eta else None
        err = f"\n      ⚠️ {html.escape(t.error_string)}" if t.error else ""
        lines.append(
            f"<b>{t.percent_done * 100:.0f}%</b> {html.escape(t.name[:70])}\n"
            f"      {speed} · залишилось {_eta(eta_s)} · {_status(t)}{err}"
        )
    text = "\n\n".join(lines) + f"\n\nГотових: {done}"
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


async def check_finished(ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Job: tell the user when a torrent the bot added has finished."""
    watchlist: Watchlist = ctx.application.bot_data["watchlist"]
    items = watchlist.items()
    if not items:
        return
    transmission: Transmission = ctx.application.bot_data["transmission"]
    try:
        torrents = {t.hash_string: t for t in await transmission.torrents(list(items))}
    except Exception as exc:  # noqa: BLE001
        log.warning("status check failed: %s", exc)
        return
    plex: Plex = ctx.application.bot_data["plex"]
    for torrent_hash, info in items.items():
        t = torrents.get(torrent_hash)
        if t is None:  # removed in Transmission
            watchlist.remove(torrent_hash)
            continue
        if t.percent_done >= 1:
            watchlist.remove(torrent_hash)
            await plex.refresh()
            await ctx.bot.send_message(
                info["chat_id"],
                f"✅ Готово: <b>{html.escape(t.name)}</b>\n📁 <code>{html.escape(info['folder'])}</code>",
                parse_mode=ParseMode.HTML,
            )


# ---------------------------------------------------------------- startup


async def post_init(app: Application) -> None:
    await app.bot.set_my_commands([
        BotCommand("status", "Що зараз качається"),
        BotCommand("help", "Як шукати"),
    ])


def build_app(config: Config) -> Application:
    app = ApplicationBuilder().token(config.telegram_token).post_init(post_init).build()
    app.bot_data.update(
        config=config,
        prowlarr=Prowlarr(config.prowlarr_url, config.prowlarr_api_key),
        transmission=Transmission(
            config.transmission_host,
            config.transmission_port,
            config.transmission_user,
            config.transmission_password,
        ),
        plex=Plex(config.plex_url, config.plex_token),
        watchlist=Watchlist(config.state_file),
    )
    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("s", on_text))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_button))
    app.job_queue.run_repeating(check_finished, interval=config.check_interval_sec, first=30)
    return app


def main() -> None:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = Config.from_env()
    if not config.allowed_user_ids:
        log.warning("ALLOWED_USER_IDS is empty: the bot will refuse everyone and show their ID")
    build_app(config).run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
