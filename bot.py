import asyncio
import json
import os
from pathlib import Path
from typing import Dict, List

from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("BOT_TOKEN not set. Copy .env.example to .env and set BOT_TOKEN")

BASE_DIR = Path(__file__).parent
CONTENT_PATH = BASE_DIR / "data" / "content.json"
PROGRESS_PATH = BASE_DIR / "data" / "progress.json"
LOCK = asyncio.Lock()

bot = Bot(TOKEN)
dp = Dispatcher()

# ---- storage helpers ----
async def load_content() -> Dict:
    return json.loads((await asyncio.to_thread(CONTENT_PATH.read_text)))

async def load_progress() -> Dict:
    try:
        text = await asyncio.to_thread(PROGRESS_PATH.read_text)
        return json.loads(text) if text.strip() else {}
    except FileNotFoundError:
        return {}

async def save_progress(progress: Dict):
    async with LOCK:
        await asyncio.to_thread(PROGRESS_PATH.write_text, json.dumps(progress, ensure_ascii=False, indent=2))

# ---- keyboards ----
async def build_menu_markup(progress: Dict) -> InlineKeyboardMarkup:
    content = await load_content()
    kb = InlineKeyboardMarkup(row_width=3)
    for idx, topic in enumerate(content["topics"]):
        title = topic["title"]
        user_topics = progress.get("topics", {})
        completed = False
        if str(idx) in user_topics:
            completed = user_topics[str(idx)].get("completed", False)
        label = f"{idx+1}. {title} {'✅' if completed else ''}".strip()
        kb.add(InlineKeyboardButton(text=label, callback_data=f"topic:{idx}"))
    return kb

def build_card_markup(topic_index: int, card_index: int):
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton(text="⬅️ Назад", callback_data=f"nav:{topic_index}:{card_index}:back"),
        InlineKeyboardButton(text="➡️ Вперед", callback_data=f"nav:{topic_index}:{card_index}:next"),
    )
    kb.add(InlineKeyboardButton(text="🔙 К списку", callback_data="menu"))
    return kb

# ---- handlers ----
@dp.message(Command(commands=["start"]))
async def cmd_start(message: types.Message):
    progress = await load_progress()
    # ensure user structure
    uid = str(message.from_user.id)
    if uid not in progress:
        progress[uid] = {"topics": {}}
        await save_progress(progress)
    user_progress = progress[uid]
    kb = await build_menu_markup(user_progress)
    await message.answer("Привет! Выбери тему:", reply_markup=kb)

@dp.callback_query(lambda c: c.data and c.data.startswith("topic:"))
async def topic_selected(cb: types.CallbackQuery):
    await cb.answer()
    _, sidx = cb.data.split(":")
    topic_index = int(sidx)
    await send_card(cb.from_user.id, cb.message, topic_index, 0)

@dp.callback_query(lambda c: c.data and c.data == "menu")
async def to_menu(cb: types.CallbackQuery):
    await cb.answer()
    progress = await load_progress()
    uid = str(cb.from_user.id)
    user_progress = progress.get(uid, {"topics": {}})
    kb = await build_menu_markup(user_progress)
    await cb.message.edit_text("Выбери тему:", reply_markup=kb)

@dp.callback_query(lambda c: c.data and c.data.startswith("nav:"))
async def navigate(cb: types.CallbackQuery):
    await cb.answer()
    parts = cb.data.split(":")
    _, topic_index_s, card_index_s, action = parts
    topic_index = int(topic_index_s)
    card_index = int(card_index_s)

    progress = await load_progress()
    uid = str(cb.from_user.id)
    if uid not in progress:
        progress[uid] = {"topics": {}}
    user_topics = progress[uid].setdefault("topics", {})
    t = user_topics.setdefault(str(topic_index), {"read_cards": [], "completed": False})

    # mark current card as read when going next
    if action == "next":
        if card_index not in t["read_cards"]:
            t["read_cards"].append(card_index)
        # advance
        content = await load_content()
        cards = content["topics"][topic_index]["cards"]
        next_index = card_index + 1
        if next_index >= len(cards):
            # completed
            t["completed"] = True
            await save_progress(progress)
            # go back to menu and update
            kb = await build_menu_markup(progress[uid])
            await cb.message.edit_text(f"Тема '{content['topics'][topic_index]['title']}' пройдена!", reply_markup=kb)
            return
        else:
            await save_progress(progress)
            await send_card(cb.from_user.id, cb.message, topic_index, next_index)
            return

    if action == "back":
        # as user requested, go back to menu
        kb = await build_menu_markup(progress[uid])
        await cb.message.edit_text("Выбери тему:", reply_markup=kb)
        return

# ---- utilities ----
async def send_card(user_id: int, message_obj: types.Message, topic_index: int, card_index: int):
    content = await load_content()
    topic = content["topics"][topic_index]
    cards = topic["cards"]
    text = cards[card_index]

    progress = await load_progress()
    uid = str(user_id)
    if uid not in progress:
        progress[uid] = {"topics": {}}
    user_topics = progress[uid].setdefault("topics", {})
    t = user_topics.setdefault(str(topic_index), {"read_cards": [], "completed": False})

    is_read = card_index in t["read_cards"] or t.get("completed", False)
    header = "✅ Прочитано" if is_read else "✖️ Не прочитано"
    full_text = f"{header}\n\n{text}"
    kb = build_card_markup(topic_index, card_index)
    try:
        await message_obj.edit_text(full_text, reply_markup=kb)
    except Exception:
        # fallback: send new message
        await bot.send_message(user_id, full_text, reply_markup=kb)

# ---- run ----
if __name__ == "__main__":
    import asyncio

    print("Бот запускается...")
    dp.run_polling(bot)
