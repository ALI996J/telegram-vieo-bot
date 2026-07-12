"""
بوت تلكرام لتحميل الفيديوهات من الروابط
=========================================

المتطلبات (نصبها مرة وحدة في التيرمنال):
    pip install python-telegram-bot yt-dlp --upgrade

قبل التشغيل:
1. سوّي بوت جديد عن طريق @BotFather على تلكرام، وخذ الـ Token.
2. حط التوكن مكان "ضع_التوكن_هنا" بالأسفل.
3. تأكد إن عندك ffmpeg مثبت على جهازك (مطلوب لدمج الصوت والفيديو أحياناً):
   - ويندوز: نزّل من ffmpeg.org وضيفه للـ PATH
   - لينكس: sudo apt install ffmpeg
   - ماك: brew install ffmpeg

تشغيل البوت:
    python video_download_bot.py
"""

import os
import logging
import yt_dlp
import imageio_ffmpeg
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, ContextTypes, filters

# مسار ffmpeg الجاهز اللي توفره مكتبة imageio-ffmpeg (يعمل في أي بيئة بدون تثبيت يدوي)
FFMPEG_PATH = imageio_ffmpeg.get_ffmpeg_exe()

# ==== الإعدادات ====
# التوكن ياخذه من متغير البيئة BOT_TOKEN (تحطه في إعدادات Railway لاحقاً)
BOT_TOKEN = os.environ.get("BOT_TOKEN", "ضع_التوكن_هنا")
DOWNLOAD_FOLDER = "downloads"
MAX_TELEGRAM_FILE_SIZE_MB = 50  # حد تليجرام لإرسال الملفات عن طريق البوت العادي

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أهلاً 👋\nأرسل لي رابط فيديو (يوتيوب، تيك توك، تويتر/X، انستقرام...) وراح أحمله لك."
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()

    if not url.startswith("http"):
        await update.message.reply_text("من فضلك أرسل رابط صحيح يبدأ بـ http أو https.")
        return

    status_msg = await update.message.reply_text("⏳ جاري تحميل الفيديو، لحظات...")

    # صيغة الفيديو: نطلب أفضل فيديو + أفضل صوت وندمجهم، ولو ما توفر ندمج، ناخذ أفضل نسخة متوفرة
    ydl_opts = {
        "outtmpl": f"{DOWNLOAD_FOLDER}/%(id)s.%(ext)s",
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "ffmpeg_location": FFMPEG_PATH,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        # يساعد بعض المواقع (يوتيوب خصوصاً) تتجاوز قيود بسيطة
        "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            file_path = ydl.prepare_filename(info)
            # بعد الدمج قد يتغير الامتداد إلى mp4
            base, _ = os.path.splitext(file_path)
            merged_path = base + ".mp4"
            if os.path.exists(merged_path):
                file_path = merged_path

        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)

        if file_size_mb > MAX_TELEGRAM_FILE_SIZE_MB:
            await status_msg.edit_text(
                f"⚠️ الفيديو حجمه {file_size_mb:.1f} MB، وهذا أكبر من حد البوتات العادية "
                f"({MAX_TELEGRAM_FILE_SIZE_MB} MB). تقدر تستخدم توكن بوت محلي (Local Bot API Server) لرفع ملفات أكبر."
            )
        else:
            await status_msg.edit_text("✅ تم التحميل، جاري الإرسال...")
            with open(file_path, "rb") as video_file:
                await update.message.reply_video(video=video_file)
            await status_msg.delete()

    except Exception as e:
        logger.error(f"خطأ أثناء التحميل: {e}")
        error_text = str(e)
        if "Unsupported URL" in error_text:
            hint = "هذا الموقع غير مدعوم حالياً."
        elif "Private" in error_text or "private" in error_text:
            hint = "الفيديو خاص (Private) ولا يمكن الوصول له."
        elif "age" in error_text.lower():
            hint = "الفيديو مقيّد بعمر معين ويحتاج تسجيل دخول."
        else:
            hint = "تأكد إن الرابط صحيح ومتاح للعامة، أو جرب رابط ثاني."
        await status_msg.edit_text(f"❌ ما قدرت أحمل الفيديو.\n{hint}")
    finally:
        # تنظيف الملف بعد الإرسال لتوفير المساحة
        try:
            if "file_path" in locals() and os.path.exists(file_path):
                os.remove(file_path)
        except Exception:
            pass


def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("البوت شغال الحين...")
    app.run_polling()


if __name__ == "__main__":
    main()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أهلاً 👋\nأرسل لي رابط فيديو (يوتيوب، تيك توك، تويتر/X، انستقرام...) وراح أحمله لك."
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()

    if not url.startswith("http"):
        await update.message.reply_text("من فضلك أرسل رابط صحيح يبدأ بـ http أو https.")
        return

    status_msg = await update.message.reply_text("⏳ جاري تحميل الفيديو، لحظات...")

    # صيغة الفيديو: نطلب أفضل فيديو + أفضل صوت وندمجهم، ولو ما توفر ندمج، ناخذ أفضل نسخة متوفرة
    ydl_opts = {
        "outtmpl": f"{DOWNLOAD_FOLDER}/%(id)s.%(ext)s",
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        # يساعد بعض المواقع (يوتيوب خصوصاً) تتجاوز قيود بسيطة
        "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            file_path = ydl.prepare_filename(info)
            # بعد الدمج قد يتغير الامتداد إلى mp4
            base, _ = os.path.splitext(file_path)
            merged_path = base + ".mp4"
            if os.path.exists(merged_path):
                file_path = merged_path

        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)

        if file_size_mb > MAX_TELEGRAM_FILE_SIZE_MB:
            await status_msg.edit_text(
                f"⚠️ الفيديو حجمه {file_size_mb:.1f} MB، وهذا أكبر من حد البوتات العادية "
                f"({MAX_TELEGRAM_FILE_SIZE_MB} MB). تقدر تستخدم توكن بوت محلي (Local Bot API Server) لرفع ملفات أكبر."
            )
        else:
            await status_msg.edit_text("✅ تم التحميل، جاري الإرسال...")
            with open(file_path, "rb") as video_file:
                await update.message.reply_video(video=video_file)
            await status_msg.delete()

    except Exception as e:
        logger.error(f"خطأ أثناء التحميل: {e}")
        error_text = str(e)
        if "Unsupported URL" in error_text:
            hint = "هذا الموقع غير مدعوم حالياً."
        elif "Private" in error_text or "private" in error_text:
            hint = "الفيديو خاص (Private) ولا يمكن الوصول له."
        elif "age" in error_text.lower():
            hint = "الفيديو مقيّد بعمر معين ويحتاج تسجيل دخول."
        else:
            hint = "تأكد إن الرابط صحيح ومتاح للعامة، أو جرب رابط ثاني."
        await status_msg.edit_text(f"❌ ما قدرت أحمل الفيديو.\n{hint}")
    finally:
        # تنظيف الملف بعد الإرسال لتوفير المساحة
        try:
            if "file_path" in locals() and os.path.exists(file_path):
                os.remove(file_path)
        except Exception:
            pass


def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("البوت شغال الحين...")
    app.run_polling()


if __name__ == "__main__":
    main()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أهلاً 👋\nأرسل لي رابط فيديو (يوتيوب، تيك توك، تويتر/X، انستقرام...) وراح أحمله لك."
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()

    if not url.startswith("http"):
        await update.message.reply_text("من فضلك أرسل رابط صحيح يبدأ بـ http أو https.")
        return

    status_msg = await update.message.reply_text("⏳ جاري تحميل الفيديو، لحظات...")

    ydl_opts = {
        "outtmpl": f"{DOWNLOAD_FOLDER}/%(id)s.%(ext)s",
        "format": "best[ext=mp4]/best",
        "noplaylist": True,
        "quiet": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            file_path = ydl.prepare_filename(info)

        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)

        if file_size_mb > MAX_TELEGRAM_FILE_SIZE_MB:
            await status_msg.edit_text(
                f"⚠️ الفيديو حجمه {file_size_mb:.1f} MB، وهذا أكبر من حد البوتات العادية "
                f"({MAX_TELEGRAM_FILE_SIZE_MB} MB). تقدر تستخدم توكن بوت محلي (Local Bot API Server) لرفع ملفات أكبر."
            )
        else:
            await status_msg.edit_text("✅ تم التحميل، جاري الإرسال...")
            with open(file_path, "rb") as video_file:
                await update.message.reply_video(video=video_file)
            await status_msg.delete()

    except Exception as e:
        logger.error(f"خطأ أثناء التحميل: {e}")
        await status_msg.edit_text(
            "❌ ما قدرت أحمل الفيديو. تأكد إن الرابط صحيح ومتاح للعامة، أو جرب رابط ثاني."
        )
    finally:
        # تنظيف الملف بعد الإرسال لتوفير المساحة
        try:
            if "file_path" in locals() and os.path.exists(file_path):
                os.remove(file_path)
        except Exception:
            pass


def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("البوت شغال الحين...")
    app.run_polling()


if __name__ == "__main__":
    main()
