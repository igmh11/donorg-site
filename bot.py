import asyncio
import logging
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN, MAIN_ADMIN_IDS, SERVICE_ADMINS, PRIVACY_TEXT
from database import init_db, create_application, get_application, list_applications, update_status, save_admin_message, find_applicant_by_admin_message

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

DIRECTIONS = [
    "ЛЧС",
    "Инженерно-техническая служба",
    "Административная служба",
    "Спортивное направление / страйкбол",
]
CITIES = ["Донецк", "Макеевка", "Другой город"]
DISTRICTS = [
    "Ворошиловский", "Киевский", "Калининский", "Кировский",
    "Куйбышевский", "Ленинский", "Петровский", "Пролетарский",
    "Будённовский", "Киевский"
]
STATUSES = {
    "new": "Новая",
    "review": "Рассматривается",
    "interview": "Приглашён на собеседование",
    "accepted": "Принят",
    "rejected": "Отказ",
    "clarify": "Требует уточнения",
}

class Form(StatesGroup):
    consent = State()
    name = State()
    age = State()
    city = State()
    district = State()
    other_city = State()
    directions = State()
    experience = State()
    motivation = State()
    review = State()
    question = State()

class AdminReply(StatesGroup):
    waiting_reply = State()

def kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)

def consent_kb():
    return kb([[InlineKeyboardButton(text="Согласен, продолжить", callback_data="consent:yes")],
               [InlineKeyboardButton(text="Не согласен", callback_data="consent:no")]])

def city_kb():
    return kb([[InlineKeyboardButton(text=c, callback_data=f"city:{i}")] for i,c in enumerate(CITIES)])

def district_kb():
    return kb([[InlineKeyboardButton(text=d, callback_data=f"district:{i}")] for i,d in enumerate(DISTRICTS)])

def directions_kb(selected):
    rows = []
    for i, d in enumerate(DIRECTIONS):
        mark = "☑" if d in selected else "□"
        rows.append([InlineKeyboardButton(text=f"{mark} {d}", callback_data=f"dir:{i}")])
    mark = "☑" if "Ещё не определился" in selected else "□"
    rows.append([InlineKeyboardButton(text=f"{mark} Ещё не определился", callback_data="dir:undecided")])
    rows.append([InlineKeyboardButton(text="Продолжить", callback_data="dir:done")])
    return kb(rows)

def review_kb():
    return kb([
        [InlineKeyboardButton(text="Отправить анкету", callback_data="submit")],
        [InlineKeyboardButton(text="Заполнить заново", callback_data="restart")],
    ])

def post_submit_kb():
    return kb([
        [InlineKeyboardButton(text="Задать вопрос", callback_data="ask_question")],
        [InlineKeyboardButton(text="Статус заявки", callback_data="my_status")],
    ])

def status_kb(app_id):
    return kb([
        [InlineKeyboardButton(text="Рассматривается", callback_data=f"status:{app_id}:review")],
        [InlineKeyboardButton(text="На собеседование", callback_data=f"status:{app_id}:interview")],
        [InlineKeyboardButton(text="Принят", callback_data=f"status:{app_id}:accepted"),
         InlineKeyboardButton(text="Отказ", callback_data=f"status:{app_id}:rejected")],
        [InlineKeyboardButton(text="Требует уточнения", callback_data=f"status:{app_id}:clarify")],
    ])

def is_main_admin(user_id):
    return user_id in MAIN_ADMIN_IDS

def is_any_admin(user_id):
    return is_main_admin(user_id) or any(user_id in ids for ids in SERVICE_ADMINS.values())

def assigned_services(user_id):
    return [service for service, ids in SERVICE_ADMINS.items() if user_id in ids]

def format_application(a):
    city = a["city"]
    if a["district"]:
        city += f", район: {a['district']}"
    if a["other_city"]:
        city = a["other_city"] + " (индивидуальное рассмотрение)"
    return (
        f"Заявка {a['app_no']}\n"
        f"Имя: {a['name']}\nВозраст: {a['age']}\n"
        f"Город: {city}\n"
        f"Telegram: @{a['username']}" if a["username"] else
        f"Заявка {a['app_no']}\nИмя: {a['name']}\nВозраст: {a['age']}\nГород: {city}\nTelegram ID: {a['user_id']}"
    ) + (
        f"\nЖелаемые направления: {a['directions']}\n"
        f"Навыки и опыт: {a['experience'] or 'Не указано'}\n"
        f"Мотивация: {a['motivation'] or 'Не указана'}\n"
        f"Статус: {STATUSES.get(a['status'], a['status'])}"
    )

async def notify_admins(text, app_id=None, directions=None):
    recipients = set(MAIN_ADMIN_IDS)
    if directions:
        for service in directions:
            recipients.update(SERVICE_ADMINS.get(service, []))
    for admin_id in recipients:
        try:
            sent = await bot.send_message(admin_id, text, reply_markup=status_kb(app_id) if app_id and is_main_admin(admin_id) else None)
            if app_id:
                save_admin_message(admin_id, sent.message_id, app_id)
        except Exception as e:
            logging.warning("Не удалось отправить уведомление админу %s: %s", admin_id, e)

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Добро пожаловать в DonOrg!\n\n"
        "Этот бот предназначен для первичного обращения и сбора анкеты. "
        "Заполнение анкеты не означает автоматического принятия в организацию. "
        "После рассмотрения руководство при необходимости пригласит вас на личное собеседование.\n\n"
        "Не отправляйте паспортные данные, домашний адрес, сведения о здоровье или другую избыточную личную информацию.\n\n"
        + PRIVACY_TEXT,
        reply_markup=consent_kb()
    )
    await state.set_state(Form.consent)

@dp.callback_query(Form.consent, F.data.startswith("consent:"))
async def consent(callback: CallbackQuery, state: FSMContext):
    if callback.data == "consent:no":
        await callback.message.edit_text("Без согласия на обработку данных анкету начать нельзя. Вы можете вернуться командой /start.")
        await state.clear()
        await callback.answer()
        return
    await callback.message.edit_text("Как вас зовут? Укажите имя и фамилию.")
    await state.set_state(Form.name)
    await callback.answer()

@dp.message(Form.name)
async def get_name(message: Message, state: FSMContext):
    name = message.text.strip() if message.text else ""
    if len(name) < 3 or len(name) > 80:
        await message.answer("Пожалуйста, укажите имя и фамилию (до 80 символов).")
        return
    await state.update_data(name=name)
    await message.answer("Сколько вам полных лет? Введите число.")
    await state.set_state(Form.age)

@dp.message(Form.age)
async def get_age(message: Message, state: FSMContext):
    try:
        age = int(message.text.strip())
        if not 10 <= age <= 100:
            raise ValueError
    except Exception:
        await message.answer("Введите возраст числом.")
        return
    await state.update_data(age=age)
    await message.answer("В каком городе вы проживаете?", reply_markup=city_kb())
    await state.set_state(Form.city)

@dp.callback_query(Form.city, F.data.startswith("city:"))
async def get_city(callback: CallbackQuery, state: FSMContext):
    idx = int(callback.data.split(":")[1])
    city = CITIES[idx]
    await state.update_data(city=city, district=None, other_city=None)
    if city == "Донецк":
        await callback.message.edit_text("Выберите район Донецка:", reply_markup=district_kb())
        await state.set_state(Form.district)
    elif city == "Другой город":
        await callback.message.edit_text("Укажите ваш город. Такая заявка будет рассматриваться индивидуально.")
        await state.set_state(Form.other_city)
    else:
        await state.update_data(city="Макеевка")
        await callback.message.edit_text("Город: Макеевка.\nТеперь выберите желаемые направления.")
        await state.update_data(directions=[])
        await callback.message.answer("Можно выбрать несколько вариантов.", reply_markup=directions_kb([]))
        await state.set_state(Form.directions)
    await callback.answer()

@dp.callback_query(Form.district, F.data.startswith("district:"))
async def get_district(callback: CallbackQuery, state: FSMContext):
    idx = int(callback.data.split(":")[1])
    district = DISTRICTS[idx]
    await state.update_data(district=district, directions=[])
    await callback.message.edit_text(f"Район: {district}.\nТеперь выберите желаемые направления.")
    await callback.message.answer("Можно выбрать несколько вариантов.", reply_markup=directions_kb([]))
    await state.set_state(Form.directions)
    await callback.answer()

@dp.message(Form.other_city)
async def get_other_city(message: Message, state: FSMContext):
    city = message.text.strip() if message.text else ""
    if not city or len(city) > 80:
        await message.answer("Укажите название города (до 80 символов).")
        return
    await state.update_data(other_city=city, directions=[])
    await message.answer("Теперь выберите желаемые направления.", reply_markup=directions_kb([]))
    await state.set_state(Form.directions)

@dp.callback_query(Form.directions, F.data.startswith("dir:"))
async def choose_direction(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    selected = data.get("directions", [])
    value = callback.data.split(":")[1]
    if value == "done":
        if not selected:
            await callback.answer("Выберите хотя бы один вариант.", show_alert=True)
            return
        await callback.message.edit_text("Есть ли у вас навыки или предыдущий опыт, которые могут быть полезны? Это необязательно. Напишите ответ или нажмите «Пропустить».")
        await state.set_state(Form.experience)
        await callback.message.answer(" ", reply_markup=kb([[InlineKeyboardButton(text="Пропустить", callback_data="skip:experience")]]))
        await callback.answer()
        return
    if value == "undecided":
        selected = [] if "Ещё не определился" in selected else ["Ещё не определился"]
    else:
        direction = DIRECTIONS[int(value)]
        selected = [x for x in selected if x != "Ещё не определился"]
        if direction in selected:
            selected.remove(direction)
        else:
            selected.append(direction)
    await state.update_data(directions=selected)
    await callback.message.edit_reply_markup(reply_markup=directions_kb(selected))
    await callback.answer()

@dp.callback_query(F.data == "skip:experience")
async def skip_experience(callback: CallbackQuery, state: FSMContext):
    if await state.get_state() != Form.experience:
        await callback.answer()
        return
    await state.update_data(experience="")
    await callback.message.answer("Почему вы хотите присоединиться к DonOrg? Это необязательно. Напишите ответ или нажмите «Пропустить».",
        reply_markup=kb([[InlineKeyboardButton(text="Пропустить", callback_data="skip:motivation")]]))
    await state.set_state(Form.motivation)
    await callback.answer()

@dp.message(Form.experience)
async def get_experience(message: Message, state: FSMContext):
    await state.update_data(experience=(message.text or "").strip()[:1000])
    await message.answer("Почему вы хотите присоединиться к DonOrg? Это необязательно. Напишите ответ или нажмите «Пропустить».",
        reply_markup=kb([[InlineKeyboardButton(text="Пропустить", callback_data="skip:motivation")]]))
    await state.set_state(Form.motivation)

@dp.callback_query(F.data == "skip:motivation")
async def skip_motivation(callback: CallbackQuery, state: FSMContext):
    if await state.get_state() != Form.motivation:
        await callback.answer()
        return
    await state.update_data(motivation="")
    await show_review(callback.message, state)
    await callback.answer()

@dp.message(Form.motivation)
async def get_motivation(message: Message, state: FSMContext):
    await state.update_data(motivation=(message.text or "").strip()[:1000])
    await show_review(message, state)

async def show_review(message, state):
    d = await state.get_data()
    city = d.get("city", "")
    if d.get("district"):
        city += ", " + d["district"] + " район"
    if d.get("other_city"):
        city = d["other_city"] + " (индивидуальное рассмотрение)"
    text = (
        "Проверьте анкету перед отправкой:\n\n"
        f"Имя: {d.get('name')}\nВозраст: {d.get('age')}\nГород: {city}\n"
        f"Telegram: @{message.from_user.username}" if message.from_user.username else
        f"Имя: {d.get('name')}\nВозраст: {d.get('age')}\nГород: {city}\nTelegram ID: {message.from_user.id}"
    )
    text += (
        f"\nЖелаемые направления: {', '.join(d.get('directions', []))}\n"
        f"Навыки и опыт: {d.get('experience') or 'Не указано'}\n"
        f"Мотивация: {d.get('motivation') or 'Не указана'}"
    )
    await state.set_state(Form.review)
    await message.answer(text, reply_markup=review_kb())

@dp.callback_query(Form.review, F.data == "restart")
async def restart(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer("Начнём заново. Как вас зовут? Укажите имя и фамилию.")
    await state.set_state(Form.name)
    await callback.answer()

@dp.callback_query(Form.review, F.data == "submit")
async def submit(callback: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    user = callback.from_user
    app_no, app_id = create_application(
        user_id=user.id, username=user.username or "", name=d["name"], age=d["age"],
        city=d["city"], district=d.get("district") or "", other_city=d.get("other_city") or "",
        directions=", ".join(d["directions"]), experience=d.get("experience") or "",
        motivation=d.get("motivation") or ""
    )
    await callback.message.edit_text(
        f"Ваша анкета отправлена!\n\nНомер заявки: {app_no}\n"
        "Руководство DonOrg рассмотрит её. При необходимости с вами свяжутся для личного собеседования."
    )
    await callback.message.answer("Что вы хотите сделать дальше?", reply_markup=post_submit_kb())
    a = get_application(app_id)
    await notify_admins("Поступила новая анкета:\n\n" + format_application(a), app_id, d["directions"])
    await state.clear()
    await callback.answer("Анкета зарегистрирована")

@dp.callback_query(F.data == "my_status")
async def my_status(callback: CallbackQuery):
    a = get_application(user_id=callback.from_user.id)
    if not a:
        await callback.answer("Заявка не найдена.", show_alert=True)
    else:
        await callback.message.answer(f"Заявка {a['app_no']}: {STATUSES.get(a['status'], a['status'])}")
        await callback.answer()

@dp.callback_query(F.data == "ask_question")
async def ask_question(callback: CallbackQuery, state: FSMContext):
    a = get_application(user_id=callback.from_user.id)
    if not a:
        await callback.answer("Сначала отправьте анкету.", show_alert=True)
        return
    await callback.message.answer("Напишите ваш вопрос одним сообщением. Он будет отправлен главному администратору DonOrg.")
    await state.set_state(Form.question)
    await callback.answer()

@dp.message(Form.question)
async def receive_question(message: Message, state: FSMContext):
    a = get_application(user_id=message.from_user.id)
    if not a:
        await message.answer("Не удалось найти вашу заявку.")
        await state.clear()
        return
    text = f"Вопрос по заявке {a['app_no']}\nОт: {a['name']} (@{a['username'] or 'username не указан'}, ID {a['user_id']})\n\n{message.text or '[не текстовое сообщение]'}"
    for admin_id in MAIN_ADMIN_IDS:
        try:
            sent = await bot.send_message(admin_id, text)
            save_admin_message(admin_id, sent.message_id, a["id"])
        except Exception as e:
            logging.warning("Не удалось доставить вопрос: %s", e)
    await message.answer("Ваш вопрос передан главному администратору. Ответ придёт сюда.")
    await state.clear()

@dp.callback_query(F.data.startswith("status:"))
async def change_status(callback: CallbackQuery):
    if not is_main_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return
    _, app_id, status = callback.data.split(":")
    if status not in STATUSES:
        await callback.answer("Неизвестный статус.")
        return
    a = get_application(int(app_id))
    if not a:
        await callback.answer("Заявка не найдена.")
        return
    update_status(int(app_id), status)
    await bot.send_message(a["user_id"], f"Статус вашей заявки {a['app_no']} изменён: {STATUSES[status]}.")
    await callback.answer("Статус обновлён")
    await callback.message.answer(f"Статус {a['app_no']} обновлён: {STATUSES[status]}")

@dp.message(Command("admin"))
async def admin_help(message: Message):
    if not is_any_admin(message.from_user.id):
        return
    await message.answer(
        "Панель администратора DonOrg Bot\n"
        "/applications — последние заявки\n"
        "/app DO-0001 — открыть заявку\n\n"
        "Чтобы ответить кандидату на вопрос, используйте Reply на уведомление о его вопросе."
    )

@dp.message(Command("applications"))
async def applications(message: Message):
    if not is_any_admin(message.from_user.id):
        return
    services = assigned_services(message.from_user.id)
    rows = list_applications(limit=20, services=None if is_main_admin(message.from_user.id) else services)
    if not rows:
        await message.answer("Заявок пока нет.")
        return
    await message.answer("\n\n".join(f"{r['app_no']} — {r['name']} — {STATUSES.get(r['status'], r['status'])}" for r in rows))

@dp.message(Command("app"))
async def app_detail(message: Message):
    if not is_any_admin(message.from_user.id):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.answer("Формат: /app DO-0001")
        return
    a = get_application(app_no=parts[1].strip().upper())
    if not a:
        await message.answer("Заявка не найдена.")
        return
    if not is_main_admin(message.from_user.id):
        allowed = set(assigned_services(message.from_user.id))
        if not allowed.intersection(set(a["directions"].split(", "))):
            await message.answer("У вас нет доступа к этой заявке.")
            return
    await message.answer(format_application(a), reply_markup=status_kb(a["id"]) if is_main_admin(message.from_user.id) else None)

@dp.message(F.reply_to_message)
async def admin_reply(message: Message):
    if not is_any_admin(message.from_user.id):
        return
    target = find_applicant_by_admin_message(message.from_user.id, message.reply_to_message.message_id)
    if not target:
        return
    try:
        await bot.send_message(target["user_id"], f"Ответ главного администратора по заявке {target['app_no']}:\n\n{message.text or '[сообщение]'}")
        await message.reply("Ответ отправлен кандидату.")
    except Exception as e:
        await message.reply(f"Не удалось отправить ответ: {e}")

async def main():
    if not BOT_TOKEN:
        raise RuntimeError("Укажите BOT_TOKEN в config.py")
    await init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
