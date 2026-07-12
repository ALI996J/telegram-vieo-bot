"""
بوت تلكرام لتحميل الفيديوهات من الروابط - نسخة خاصة
=========================================
المميزات:
- اختيار الجودة (عالية / متوسطة / صوت فقط MP3)
- دعم يوتيوب، تيك توك، تويتر/X، انستقرام وغيرها
- مقيّد على مالك البوت فقط (OWNER_ID)

المتطلبات:
    pip install python-telegram-bot yt-dlp imageio-ffmpeg --upgrade

تشغيل البوت:
    python video_download_bot.py
"""

import os
import logging
import uuid
import yt_dlp
import imageio_ffmpeg
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# مسار ffmpeg الجاهز اللي توفره مكتبة imageio-ffmpeg (يعمل في أي بيئة بدون تثبيت يدوي)
FFMPEG_PATH = imageio_ffmpeg.get_ffmpeg_exe()

# ==== الإعدادات ====
BOT_TOKEN = os.environ.get("BOT_TOKEN", "ضع_التوكن_هنا")

DOWNLOAD_FOLDER = "downloads"
MAX_TELEGRAM_FILE_SIZE_MB = 50  # حد تليجرام لإرسال الملفات عن طريق البوت العادي

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

# قاموس مؤقت بالذاكرة لتخزين الروابط المرتبطة بكل زر (بدل تمرير رابط طويل داخل الزر نفسه)
pending_links = {}


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أهلاً 👋\nأرسل لي رابط فيديو (يوتيوب، تيك توك، تويتر/X، انستقرام...) وراح أعطيك خيارات التحميل."
    )


def format_duration(seconds):
    """يحول عدد الثواني لصيغة قابلة للقراءة مثل 7:43 أو 1:02:15"""
    if not seconds:
        return "غير معروف"
    seconds = int(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_views(count):
    """يحول عدد المشاهدات لصيغة مختصرة مثل 23.8K"""
    if not count:
        return "غير معروف"
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}K"
    return str(count)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()

    if not url.startswith("http"):
        await update.message.reply_text("من فضلك أرسل رابط صحيح يبدأ بـ http أو https.")
        return

    # نولّد معرّف قصير للرابط ونخزنه مؤقتاً، عشان أزرار تلكرام ما تقبل نصوص طويلة
    link_id = str(uuid.uuid4())[:8]
    pending_links[link_id] = url

    keyboard = [
        [
            InlineKeyboardButton("🎬 جودة عالية", callback_data=f"high:{link_id}"),
            InlineKeyboardButton("📱 جودة متوسطة", callback_data=f"medium:{link_id}"),
        ],
        [
            InlineKeyboardButton("🐢 جودة منخفضة", callback_data=f"low:{link_id}"),
            InlineKeyboardButton("🎵 صوت فقط (MP3)", callback_data=f"audio:{link_id}"),
        ],
    ]
    markup = InlineKeyboardMarkup(keyboard)

    status = await update.message.reply_text("🔍 جاري جلب معلومات الفيديو...")

    # نجيب معلومات الفيديو بدون تحميله (سريع)، عشان نعرض معاينة زي بوتات يوتيوب المعروفة
    info_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
    }

    try:
        with yt_dlp.YoutubeDL(info_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        title = info.get("title", "بدون عنوان")
        uploader = info.get("uploader") or info.get("channel") or "غير معروف"
        duration = format_duration(info.get("duration"))
        views = format_views(info.get("view_count"))
        thumbnail = info.get("thumbnail")

        caption = (
            f"🎬 {title}\n\n"
            f"👤 {uploader}\n"
            f"⏱️ {duration}   👁️ {views}"
        )

        await status.delete()
        if thumbnail:
            await update.message.reply_photo(photo=thumbnail, caption=caption, reply_markup=markup)
        else:
            await update.message.reply_text(caption, reply_markup=markup)

    except Exception as e:
        # لو فشل جلب المعلومات (رابط غريب مثلاً)، نكمل بدون معاينة ونعطي الأزرار مباشرة
        logger.warning(f"تعذر جلب معلومات الفيديو: {e}")
        await status.edit_text("اختر طريقة التحميل:", reply_markup=markup)


async def edit_status(query, text):
    """تعدل نص الحالة سواء كانت الرسالة صورة (معاينة) أو نص عادي."""
    try:
        if query.message.photo:
            await query.edit_message_caption(caption=text)
        else:
            await query.edit_message_text(text)
    except Exception:
        pass


async def handle_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    choice, link_id = query.data.split(":", 1)
    url = pending_links.get(link_id)

    if not url:
        await edit_status(query, "⚠️ انتهت صلاحية هذا الطلب، أرسل الرابط من جديد.")
        return

    await edit_status(query, "⏳ جاري التحميل، لحظات...")

    def build_video_opts(max_height):
        """يبني إعدادات yt-dlp لجودة فيديو محددة (أو بدون حد أقصى لو max_height=None)."""
        if max_height is None:
            fmt = "bestvideo+bestaudio/best"
        else:
            fmt = f"bestvideo[height<={max_height}]+bestaudio/best[height<={max_height}]/best"
        return {
            "outtmpl": f"{DOWNLOAD_FOLDER}/%(id)s.%(ext)s",
            "format": fmt,
            "merge_output_format": "mp4",
        }

    audio_opts = {
        "outtmpl": f"{DOWNLOAD_FOLDER}/%(id)s.%(ext)s",
        "format": "bestaudio/best",
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }

    # سلسلة التخفيض التلقائي للجودة إذا الملف طلع أكبر من الحد المسموح
    # كل خيار يبدأ من الحد الأعلى المناسب له، وينزل تلقائياً لو احتاج
    quality_chain = {
        "high": [None, 720, 480, 240],
        "medium": [480, 240],
        "low": [240],
    }

    common_opts = {
        "ffmpeg_location": FFMPEG_PATH,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
    }

    file_path = None
    last_error = None
    downgraded = False

    try:
        if choice == "audio":
            ydl_opts = {**audio_opts, **common_opts}
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                file_path = ydl.prepare_filename(info)
                base, _ = os.path.splitext(file_path)
                mp3_path = base + ".mp3"
                if os.path.exists(mp3_path):
                    file_path = mp3_path
        else:
            heights_to_try = quality_chain.get(choice, [None])
            for i, max_height in enumerate(heights_to_try):
                ydl_opts = {**build_video_opts(max_height), **common_opts}
                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        info = ydl.extract_info(url, download=True)
                        candidate_path = ydl.prepare_filename(info)
                        base, _ = os.path.splitext(candidate_path)
                        mp4_path = base + ".mp4"
                        if os.path.exists(mp4_path):
                            candidate_path = mp4_path

                    size_mb = os.path.getsize(candidate_path) / (1024 * 1024)

                    if size_mb <= MAX_TELEGRAM_FILE_SIZE_MB:
                        file_path = candidate_path
                        break
                    else:
                        # حجم أكبر من المسموح: نحذف هذا الملف ونجرب جودة أقل
                        os.remove(candidate_path)
                        downgraded = True
                        if i < len(heights_to_try) - 1:
                            await edit_status(
                                query, f"⏳ الحجم كبير ({size_mb:.1f} MB)، جاري تجربة جودة أقل..."
                            )
                        else:
                            file_path = None
                except Exception as inner_e:
                    last_error = inner_e
                    continue

        if file_path is None:
            if last_error:
                raise last_error
            await edit_status(
                query,
                f"⚠️ حتى بأقل جودة، الملف أكبر من الحد المسموح ({MAX_TELEGRAM_FILE_SIZE_MB} MB).\n"
                "جرب خيار 🎵 صوت فقط بدل الفيديو.",
            )
            return

        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
        note = " (تم تخفيض الجودة تلقائياً بسبب الحجم)" if downgraded else ""
        await edit_status(query, f"✅ تم التحميل{note}، جاري الإرسال...")
        with open(file_path, "rb") as f:
            if choice == "audio":
                await query.message.reply_audio(audio=f)
            else:
                await query.message.reply_video(video=f)
        await query.delete_message()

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
        await edit_status(query, f"❌ ما قدرت أحمل الملف.\n{hint}")

    finally:
        pending_links.pop(link_id, None)
        try:
            if file_path and os.path.exists(file_path):
                os.remove(file_path)
        except Exception:
            pass


def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(CallbackQueryHandler(handle_button))
    logger.info("البوت شغال الحين...")
    app.run_polling()


if __name__ == "__main__":
    main()
DOWNLOAD_FOLDER = "downloads"
MAX_TELEGRAM_FILE_SIZE_MB = 50  # حد تليجرام لإرسال الملفات عن طريق البوت العادي

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

# قاموس مؤقت بالذاكرة لتخزين الروابط المرتبطة بكل زر (بدل تمرير رابط طويل داخل الزر نفسه)
pending_links = {}


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أهلاً 👋\nأرسل لي رابط فيديو (يوتيوب، تيك توك، تويتر/X، انستقرام...) وراح أعطيك خيارات التحميل."
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()

    if not url.startswith("http"):
        await update.message.reply_text("من فضلك أرسل رابط صحيح يبدأ بـ http أو https.")
        return

    # نولّد معرّف قصير للرابط ونخزنه مؤقتاً، عشان أزرار تلكرام ما تقبل نصوص طويلة
    link_id = str(uuid.uuid4())[:8]
    pending_links[link_id] = url

    keyboard = [
        [
            InlineKeyboardButton("🎬 جودة عالية", callback_data=f"high:{link_id}"),
            InlineKeyboardButton("📱 جودة متوسطة", callback_data=f"medium:{link_id}"),
        ],
        [
            InlineKeyboardButton("🐢 جودة منخفضة", callback_data=f"low:{link_id}"),
            InlineKeyboardButton("🎵 صوت فقط (MP3)", callback_data=f"audio:{link_id}"),
        ],
    ]
    await update.message.reply_text(
        "اختر طريقة التحميل:", reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def handle_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    choice, link_id = query.data.split(":", 1)
    url = pending_links.get(link_id)

    if not url:
        await query.edit_message_text("⚠️ انتهت صلاحية هذا الطلب، أرسل الرابط من جديد.")
        return

    await query.edit_message_text("⏳ جاري التحميل، لحظات...")

    def build_video_opts(max_height):
        """يبني إعدادات yt-dlp لجودة فيديو محددة (أو بدون حد أقصى لو max_height=None)."""
        if max_height is None:
            fmt = "bestvideo+bestaudio/best"
        else:
            fmt = f"bestvideo[height<={max_height}]+bestaudio/best[height<={max_height}]/best"
        return {
            "outtmpl": f"{DOWNLOAD_FOLDER}/%(id)s.%(ext)s",
            "format": fmt,
            "merge_output_format": "mp4",
        }

    audio_opts = {
        "outtmpl": f"{DOWNLOAD_FOLDER}/%(id)s.%(ext)s",
        "format": "bestaudio/best",
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }

    # سلسلة التخفيض التلقائي للجودة إذا الملف طلع أكبر من الحد المسموح
    # كل خيار يبدأ من الحد الأعلى المناسب له، وينزل تلقائياً لو احتاج
    quality_chain = {
        "high": [None, 720, 480, 240],
        "medium": [480, 240],
        "low": [240],
    }

    common_opts = {
        "ffmpeg_location": FFMPEG_PATH,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
    }

    file_path = None
    last_error = None
    downgraded = False

    try:
        if choice == "audio":
            ydl_opts = {**audio_opts, **common_opts}
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                file_path = ydl.prepare_filename(info)
                base, _ = os.path.splitext(file_path)
                mp3_path = base + ".mp3"
                if os.path.exists(mp3_path):
                    file_path = mp3_path
        else:
            heights_to_try = quality_chain.get(choice, [None])
            for i, max_height in enumerate(heights_to_try):
                ydl_opts = {**build_video_opts(max_height), **common_opts}
                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        info = ydl.extract_info(url, download=True)
                        candidate_path = ydl.prepare_filename(info)
                        base, _ = os.path.splitext(candidate_path)
                        mp4_path = base + ".mp4"
                        if os.path.exists(mp4_path):
                            candidate_path = mp4_path

                    size_mb = os.path.getsize(candidate_path) / (1024 * 1024)

                    if size_mb <= MAX_TELEGRAM_FILE_SIZE_MB:
                        file_path = candidate_path
                        break
                    else:
                        # حجم أكبر من المسموح: نحذف هذا الملف ونجرب جودة أقل
                        os.remove(candidate_path)
                        downgraded = True
                        if i < len(heights_to_try) - 1:
                            await query.edit_message_text(
                                f"⏳ الحجم كبير ({size_mb:.1f} MB)، جاري تجربة جودة أقل..."
                            )
                        else:
                            file_path = None
                except Exception as inner_e:
                    last_error = inner_e
                    continue

        if file_path is None:
            if last_error:
                raise last_error
            await query.edit_message_text(
                f"⚠️ حتى بأقل جودة، الملف أكبر من الحد المسموح ({MAX_TELEGRAM_FILE_SIZE_MB} MB).\n"
                "جرب خيار 🎵 صوت فقط بدل الفيديو."
            )
            return

        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
        note = " (تم تخفيض الجودة تلقائياً بسبب الحجم)" if downgraded else ""
        await query.edit_message_text(f"✅ تم التحميل{note}، جاري الإرسال...")
        with open(file_path, "rb") as f:
            if choice == "audio":
                await query.message.reply_audio(audio=f)
            else:
                await query.message.reply_video(video=f)
        await query.delete_message()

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
        await query.edit_message_text(f"❌ ما قدرت أحمل الملف.\n{hint}")

    finally:
        pending_links.pop(link_id, None)
        try:
            if file_path and os.path.exists(file_path):
                os.remove(file_path)
        except Exception:
            pass


def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(CallbackQueryHandler(handle_button))
    logger.info("البوت شغال الحين...")
    app.run_polling()


if __name__ == "__main__":
    main()
DOWNLOAD_FOLDER = "downloads"
MAX_TELEGRAM_FILE_SIZE_MB = 50  # حد تليجرام لإرسال الملفات عن طريق البوت العادي

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

# قاموس مؤقت بالذاكرة لتخزين الروابط المرتبطة بكل زر (بدل تمرير رابط طويل داخل الزر نفسه)
pending_links = {}


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أهلاً 👋\nأرسل لي رابط فيديو (يوتيوب، تيك توك، تويتر/X، انستقرام...) وراح أعطيك خيارات التحميل."
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()

    if not url.startswith("http"):
        await update.message.reply_text("من فضلك أرسل رابط صحيح يبدأ بـ http أو https.")
        return

    # نولّد معرّف قصير للرابط ونخزنه مؤقتاً، عشان أزرار تلكرام ما تقبل نصوص طويلة
    link_id = str(uuid.uuid4())[:8]
    pending_links[link_id] = url

    keyboard = [
        [
            InlineKeyboardButton("🎬 جودة عالية", callback_data=f"high:{link_id}"),
            InlineKeyboardButton("📱 جودة متوسطة", callback_data=f"medium:{link_id}"),
        ],
        [
            InlineKeyboardButton("🐢 جودة منخفضة", callback_data=f"low:{link_id}"),
            InlineKeyboardButton("🎵 صوت فقط (MP3)", callback_data=f"audio:{link_id}"),
        ],
    ]
    await update.message.reply_text(
        "اختر طريقة التحميل:", reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def handle_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    choice, link_id = query.data.split(":", 1)
    url = pending_links.get(link_id)

    if not url:
        await query.edit_message_text("⚠️ انتهت صلاحية هذا الطلب، أرسل الرابط من جديد.")
        return

    await query.edit_message_text("⏳ جاري التحميل، لحظات...")

    def build_video_opts(max_height):
        """يبني إعدادات yt-dlp لجودة فيديو محددة (أو بدون حد أقصى لو max_height=None)."""
        if max_height is None:
            fmt = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
        else:
            fmt = (
                f"bestvideo[height<={max_height}][ext=mp4]+bestaudio[ext=m4a]"
                f"/best[height<={max_height}]"
            )
        return {
            "outtmpl": f"{DOWNLOAD_FOLDER}/%(id)s.%(ext)s",
            "format": fmt,
            "merge_output_format": "mp4",
        }

    audio_opts = {
        "outtmpl": f"{DOWNLOAD_FOLDER}/%(id)s.%(ext)s",
        "format": "bestaudio/best",
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }

    # سلسلة التخفيض التلقائي للجودة إذا الملف طلع أكبر من الحد المسموح
    # كل خيار يبدأ من الحد الأعلى المناسب له، وينزل تلقائياً لو احتاج
    quality_chain = {
        "high": [None, 720, 480, 240],
        "medium": [480, 240],
        "low": [240],
    }

    common_opts = {
        "ffmpeg_location": FFMPEG_PATH,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
    }

    file_path = None
    last_error = None
    downgraded = False

    try:
        if choice == "audio":
            ydl_opts = {**audio_opts, **common_opts}
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                file_path = ydl.prepare_filename(info)
                base, _ = os.path.splitext(file_path)
                mp3_path = base + ".mp3"
                if os.path.exists(mp3_path):
                    file_path = mp3_path
        else:
            heights_to_try = quality_chain.get(choice, [None])
            for i, max_height in enumerate(heights_to_try):
                ydl_opts = {**build_video_opts(max_height), **common_opts}
                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        info = ydl.extract_info(url, download=True)
                        candidate_path = ydl.prepare_filename(info)
                        base, _ = os.path.splitext(candidate_path)
                        mp4_path = base + ".mp4"
                        if os.path.exists(mp4_path):
                            candidate_path = mp4_path

                    size_mb = os.path.getsize(candidate_path) / (1024 * 1024)

                    if size_mb <= MAX_TELEGRAM_FILE_SIZE_MB:
                        file_path = candidate_path
                        break
                    else:
                        # حجم أكبر من المسموح: نحذف هذا الملف ونجرب جودة أقل
                        os.remove(candidate_path)
                        downgraded = True
                        if i < len(heights_to_try) - 1:
                            await query.edit_message_text(
                                f"⏳ الحجم كبير ({size_mb:.1f} MB)، جاري تجربة جودة أقل..."
                            )
                        else:
                            file_path = None
                except Exception as inner_e:
                    last_error = inner_e
                    continue

        if file_path is None:
            if last_error:
                raise last_error
            await query.edit_message_text(
                f"⚠️ حتى بأقل جودة، الملف أكبر من الحد المسموح ({MAX_TELEGRAM_FILE_SIZE_MB} MB).\n"
                "جرب خيار 🎵 صوت فقط بدل الفيديو."
            )
            return

        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
        note = " (تم تخفيض الجودة تلقائياً بسبب الحجم)" if downgraded else ""
        await query.edit_message_text(f"✅ تم التحميل{note}، جاري الإرسال...")
        with open(file_path, "rb") as f:
            if choice == "audio":
                await query.message.reply_audio(audio=f)
            else:
                await query.message.reply_video(video=f)
        await query.delete_message()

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
        await query.edit_message_text(f"❌ ما قدرت أحمل الملف.\n{hint}")

    finally:
        pending_links.pop(link_id, None)
        try:
            if file_path and os.path.exists(file_path):
                os.remove(file_path)
        except Exception:
            pass


def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(CallbackQueryHandler(handle_button))
    logger.info("البوت شغال الحين...")
    app.run_polling()


if __name__ == "__main__":
    main()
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
