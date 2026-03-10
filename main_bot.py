from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from suahada_bot import get_handlers as get_salon_handlers
from okgil_food_bot import get_handlers as get_food_handlers

BOT_TOKEN = "8531379737:AAEw3odz3pxQDpI2R8IGMsUIdZEkBqu7KpY"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "안녕하세요! 옥길동 통합 봇입니다.\n\n"
        "💇 미용실 예약:\n"
        "  '미용실 예약' 또는 '수아하다 예약'\n\n"
        "🍽️ 맛집/카페 검색:\n"
        "  '맛집' / '카페' / '한식' → 옥길동 검색\n"
        "  '부천 맛집' / '상동 카페' → 지역 지정 검색\n\n"
        "✅ 식당 예약:\n"
        "  검색 후 '1번 예약해줘'\n"
        "  '옥길장터식당 예약해줘'\n\n"
        "취소: /cancel"
    )


def main():
    print("통합 봇 시작!")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))

    # 미용실 예약 핸들러 먼저 등록 (높은 우선순위)
    for h in get_salon_handlers():
        app.add_handler(h)

    # 맛집/식당 핸들러 등록
    for h in get_food_handlers():
        app.add_handler(h)

    app.run_polling()


if __name__ == "__main__":
    main()
