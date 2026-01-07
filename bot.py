import asyncio
import logging
import csv
import io
import requests
import re
import os  # Добавлено только это

from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

# Логирование
logging.basicConfig(level=logging.INFO)

# === Только это изменение: токен из env для Bothost ===
TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise ValueError("BOT_TOKEN не найден в переменных окружения! Добавьте его в панели Bothost.")

# Ссылки (актуальные на декабрь 2025)
PASTA_CSV_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vSnQjmvBBs1hmS_xqfwnE4i9vK-ZW4B5t5wx5xvvRq5y4KmC-DC763o6XtqN2nu6_JowDRWfJE9JTPC/pub?output=csv&gid=0"
SAUCES_CSV_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vSnQjmvBBs1hmS_xqfwnE4i9vK-ZW4B5t5wx5xvvRq5y4KmC-DC763o6XtqN2nu6_JowDRWfJE9JTPC/pub?gid=1843078443&single=true&output=csv"
TOPPINGS_CSV_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vSnQjmvBBs1hmS_xqfwnE4i9vK-ZW4B5t5wx5xvvRq5y4KmC-DC763o6XtqN2nu6_JowDRWfJE9JTPC/pub?gid=1299818283&single=true&output=csv"

bot = Bot(token=TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
router = Router()

# Состояния
class BuildPasta(StatesGroup):
    choosing_pasta = State()
    choosing_sauce = State()
    choosing_toppings = State()

# Улучшенная функция загрузки данных (работает с чистым CSV и с HTML от single=true)
def load_data(url, name="данные"):
    try:
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            print(f"Ошибка загрузки {name} ({url}): статус {response.status_code}")
            return {}
        
        response.encoding = 'utf-8'
        text = response.text.strip()
        
        rows = []
        if text.startswith('название') or ',' in text.split('\n')[0]:
            # Чистый CSV
            reader = csv.reader(io.StringIO(text))
            rows = list(reader)
            print(f"{name}: чистый CSV загружен")
        else:
            # HTML/markdown таблица от single=true — парсим вручную
            print(f"{name}: получена HTML-таблица, парсим альтернативно")
            lines = [line.strip() for line in text.split('\n') if line.strip() and '|' in line]
            if len(lines) < 3:
                print(f"{name}: не удалось распарсить таблицу")
                return {}
            # Находим строку с заголовками (обычно после разделителя ---)
            header_line = lines[0]
            for i, line in enumerate(lines):
                if line.count('---') > 2:
                    header_line = lines[i-1] if i > 0 else lines[i+1]
                    break
            headers = [h.strip() for h in header_line.split('|') if h.strip()]
            for line in lines:
                if line.count('---') > 2 or not line.startswith('|'):
                    continue
                values = [v.strip() for v in line.split('|') if v.strip()]
                if len(values) == len(headers):
                    rows.append(values)
            rows.insert(0, headers)
        
        if not rows or len(rows) < 2:
            print(f"{name}: пустые данные после парсинга")
            return {}
        
        headers = [h.strip().lower() for h in rows[0]]
        print(f"{name} — заголовки: {', '.join(headers)}")
        
        # Гибкий поиск колонок
        name_idx = next((i for i, h in enumerate(headers) if 'название' in h), 0)
        kcal_idx = next((i for i, h in enumerate(headers) if 'калор' in h or 'калло' in h), None)
        p_idx = next((i for i, h in enumerate(headers) if 'белк' in h), None)
        f_idx = next((i for i, h in enumerate(headers) if 'жир' in h), None)
        c_idx = next((i for i, h in enumerate(headers) if 'углевод' in h), None)
        
        if kcal_idx is None:
            print(f"Ошибка: не найдена колонка калорий в {name} (заголовки: {headers})")
            return {}
        
        data = {}
        for row in rows[1:]:
            if len(row) < max(name_idx, kcal_idx or 0) + 1:
                continue
            name_val = row[name_idx].strip()
            if not name_val:
                continue
            
            def clean_num(val):
                if not val:
                    return 0.0
                val = str(val).replace(',', '.').split()[0].strip()
                try:
                    return float(val)
                except:
                    return 0.0
            
            data[name_val] = {
                'kcal': clean_num(row[kcal_idx]),
                'p': clean_num(row[p_idx]) if p_idx is not None else 0.0,
                'f': clean_num(row[f_idx]) if f_idx is not None else 0.0,
                'c': clean_num(row[c_idx]) if c_idx is not None else 0.0,
            }
        
        print(f"{name} успешно загружено: {len(data)} позиций")
        return data
    
    except Exception as e:
        print(f"Критическая ошибка при загрузке {name}: {e}")
        return {}

# Глобальные данные
PASTA = {}
SAUCES = {}
TOPPINGS = {}

def reload_data():
    global PASTA, SAUCES, TOPPINGS
    PASTA = load_data(PASTA_CSV_URL, "Паста")
    SAUCES = load_data(SAUCES_CSV_URL, "Соусы")
    TOPPINGS = load_data(TOPPINGS_CSV_URL, "Топпинги")

reload_data()

# Клавиатуры
def get_pasta_kb():
    if not PASTA:
        return ReplyKeyboardRemove()
    buttons = [KeyboardButton(text=name) for name in PASTA]
    buttons.append(KeyboardButton(text="Отмена"))
    return ReplyKeyboardMarkup(keyboard=[buttons[i:i+2] for i in range(0, len(buttons), 2)], resize_keyboard=True)

def get_sauce_kb():
    if not SAUCES:
        return ReplyKeyboardRemove()
    buttons = [KeyboardButton(text=name) for name in SAUCES]
    buttons.append(KeyboardButton(text="Отмена"))
    return ReplyKeyboardMarkup(keyboard=[buttons[i:i+2] for i in range(0, len(buttons), 2)], resize_keyboard=True)

def get_toppings_kb():
    if not TOPPINGS:
        return ReplyKeyboardRemove()
    buttons = [KeyboardButton(text=name) for name in TOPPINGS]
    buttons += [KeyboardButton(text="Готово!"), KeyboardButton(text="Отмена")]
    return ReplyKeyboardMarkup(keyboard=[buttons[i:i+2] for i in range(0, len(buttons), 2)], resize_keyboard=True)

# Расчёт итога
def calculate(pasta, sauce, toppings):
    total = {'kcal': 0.0, 'p': 0.0, 'f': 0.0, 'c': 0.0}
    
    total['kcal'] += PASTA.get(pasta, {}).get('kcal', 0)
    total['p'] += PASTA.get(pasta, {}).get('p', 0)
    total['f'] += PASTA.get(pasta, {}).get('f', 0)
    total['c'] += PASTA.get(pasta, {}).get('c', 0)
    
    total['kcal'] += SAUCES.get(sauce, {}).get('kcal', 0)
    total['p'] += SAUCES.get(sauce, {}).get('p', 0)
    total['f'] += SAUCES.get(sauce, {}).get('f', 0)
    total['c'] += SAUCES.get(sauce, {}).get('c', 0)
    
    for t in toppings:
        total['kcal'] += TOPPINGS.get(t, {}).get('kcal', 0)
        total['p'] += TOPPINGS.get(t, {}).get('p', 0)
        total['f'] += TOPPINGS.get(t, {}).get('f', 0)
        total['c'] += TOPPINGS.get(t, {}).get('c', 0)
    
    total['kcal'] = round(total['kcal'])
    total['p'] = round(total['p'], 1)
    total['f'] = round(total['f'], 1)
    total['c'] = round(total['c'], 1)
    
    return total

# Хендлеры
@router.message(CommandStart(), Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    if not PASTA:
        await message.answer("Ошибка загрузки данных пасты. Попробуй позже.")
        return
    await message.answer(
        "🍝 Добро пожаловать в калькулятор пасты!\n"
        "Соберём твоё блюдо и посчитаем калории + БЖУ.\n\n"
        "Шаг 1: выбери форму пасты:",
        reply_markup=get_pasta_kb()
    )
    await state.set_state(BuildPasta.choosing_pasta)

@router.message(BuildPasta.choosing_pasta)
async def process_pasta(message: Message, state: FSMContext):
    if message.text == "Отмена":
        await state.clear()
        await message.answer("Сборка отменена.\n\nХочешь собрать пасту? Выбери форму:", reply_markup=get_pasta_kb())
        await state.set_state(BuildPasta.choosing_pasta)
        return
    if message.text not in PASTA:
        await message.answer("Выбери пасту из кнопок ниже!")
        return
    await state.update_data(pasta=message.text)
    await message.answer(f"Паста: {message.text}\n\nШаг 2: выбери соус:", reply_markup=get_sauce_kb())
    await state.set_state(BuildPasta.choosing_sauce)

@router.message(BuildPasta.choosing_sauce)
async def process_sauce(message: Message, state: FSMContext):
    if message.text == "Отмена":
        await state.clear()
        await message.answer("Сборка отменена.\n\nХочешь собрать пасту? Выбери форму:", reply_markup=get_pasta_kb())
        await state.set_state(BuildPasta.choosing_pasta)
        return
    if message.text not in SAUCES:
        await message.answer("Выбери соус из кнопок ниже!")
        return
    await state.update_data(sauce=message.text)
    await state.update_data(toppings=[])
    await message.answer(
        f"Соус: {message.text}\n\nШаг 3: выбери начинки (можно несколько, потом «Готово!»).\n"
        "Без начинок — сразу жми «Готово!»:",
        reply_markup=get_toppings_kb()
    )
    await state.set_state(BuildPasta.choosing_toppings)

@router.message(BuildPasta.choosing_toppings)
async def process_toppings(message: Message, state: FSMContext):
    if message.text == "Отмена":
        await state.clear()
        await message.answer("Сборка отменена.\n\nХочешь собрать пасту? Выбери форму:", reply_markup=get_pasta_kb())
        await state.set_state(BuildPasta.choosing_pasta)
        return
    
    if message.text == "Готово!":
        data = await state.get_data()
        pasta = data.get('pasta')
        sauce = data.get('sauce')
        toppings = data.get('toppings', [])
        
        total = calculate(pasta, sauce, toppings)
        
        toppings_str = ", ".join(toppings) if toppings else "без начинок"
        
        result = (
            f"🍝 Твоя паста готова!\n\n"
            f"Паста: {pasta}\n"
            f"Соус: {sauce}\n"
            f"Начинки: {toppings_str}\n\n"
            f"📊 Итого за порцию:\n"
            f"🔥 {total['kcal']} ккал 🔥\n"
            f"Белки: {total['p']} г\n"
            f"Жиры: {total['f']} г\n"
            f"Углеводы: {total['c']} г"
        )
        
        kb = ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="Собрать ещё одну пасту")]],
            resize_keyboard=True
        )
        await message.answer(result, reply_markup=kb)
        await state.clear()
        return
    
    if message.text in TOPPINGS:
        data = await state.get_data()
        toppings = data.get('toppings', [])
        if message.text not in toppings:
            toppings.append(message.text)
            await state.update_data(toppings=toppings)
            await message.answer(f"Добавлено: {message.text}\nСейчас: {', '.join(toppings) or 'ничего'}")
        else:
            await message.answer("Уже добавлено!")
    else:
        await message.answer("Выбери из кнопок ниже!")

@router.message(F.text == "Собрать ещё одну пасту")
async def new_pasta(message: Message, state: FSMContext):
    await cmd_start(message, state)

dp.include_router(router)

async def main():
    print("Бот запущен! Загрузка данных...")
    reload_data()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
