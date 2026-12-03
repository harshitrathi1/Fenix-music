import os
import re
import glob
import threading
from flask import Flask
import telebot
from telebot import types
import yt_dlp

# Render के Environment Variable से टोकन लेगा (या टेस्टिंग के लिए यहाँ अपना नया टोकन डालें)
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9097015158:AAEh7q-c2SsxqKiDfGN8yM_d-eHRp977L9E")
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

app = Flask(__name__)

# अस्थायी डाउनलोड फोल्डर
DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# सर्च रिजल्ट्स स्टोर करने के लिए
search_cache = {}

# Render को एक्टिव रखने के लिए वेब सर्वर
@app.route("/")
def home():
    return "Music & Video Downloader Bot is Running!"

def run_web():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

def clean_file(filepath):
    try:
        if filepath and os.path.exists(filepath):
            os.remove(filepath)
    except Exception:
        pass

# /start कमांड
@bot.message_handler(commands=["start", "help"])
def send_welcome(message):
    text = (
        "👋 <b>नमस्ते! मैं आपका म्यूज़िक और वीडियो बॉट हूँ।</b>\n\n"
        "🎵 <b>गाना सुनने के लिए:</b> किसी भी गाने का नाम लिखें (जैसे: <i>Kesariya</i> या <i>Rukna Nahi Hai</i>)। "
        "मैं आपको 5 विकल्प दूँगा, जिस पर क्लिक करते ही गाना यहीं टेलीग्राम में चलने लगेगा!\n\n"
        "🎬 <b>वीडियो डाउनलोड करने के लिए:</b> YouTube (Shorts/Videos) या Instagram (Reels/Post/Story) का लिंक सीधे यहाँ पेस्ट करें।"
    )
    bot.reply_to(message, text)

# लिंक या गाने का नाम हैंडल करना
@bot.message_handler(func=lambda message: True)
def handle_text(message):
    query = message.text.strip()
    
    # चेक करें कि क्या यूजर ने YouTube या Instagram का लिंक भेजा है
    url_pattern = r"(https?://(?:www\.|m\.)?(?:youtube\.com|youtu\.be|instagram\.com)/\S+)"
    match = re.search(url_pattern, query)
    
    if match:
        url = match.group(1)
        threading.Thread(target=process_video_download, args=(message, url)).start()
    else:
        threading.Thread(target=search_music, args=(message, query)).start()

# म्यूज़िक सर्च फंक्शन (टॉप 5 रिजल्ट्स)
def search_music(message, query):
    status_msg = bot.reply_to(message, f"🔍 <b>'{query}'</b> के लिए गाने खोजे जा रहे हैं...")
    
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "default_search": "ytsearch5",
    }
    
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch5:{query}", download=False)
            entries = info.get("entries", [])
            
        if not entries:
            bot.edit_message_text("❌ कोई गाना नहीं मिला। कृपया दूसरा नाम लिखकर देखें।", message.chat.id, status_msg.message_id)
            return

        markup = types.InlineKeyboardMarkup(row_width=1)
        user_id = message.from_user.id
        search_cache[user_id] = {}

        for idx, entry in enumerate(entries[:5]):
            title = entry.get("title", "Unknown Song")[:45]
            duration = entry.get("duration")
            dur_str = f" ({int(duration//60)}:{int(duration%60):02d})" if duration else ""
            video_id = entry.get("id")
            
            search_cache[user_id][str(idx)] = {
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "title": entry.get("title", "Audio")
            }
            
            btn = types.InlineKeyboardButton(
                text=f"▶️ {title}{dur_str}",
                callback_data=f"play_{user_id}_{idx}"
            )
            markup.add(btn)

        bot.edit_message_text(
            f"🎶 <b>'{query}'</b> के लिए टॉप 5 रिजल्ट्स:\n<i>प्ले करने के लिए नीचे किसी भी गाने पर टैप करें:</i>",
            message.chat.id,
            status_msg.message_id,
            reply_markup=markup
        )
    except Exception as e:
        bot.edit_message_text(f"⚠️ सर्च करने में समस्या आई: <code>{str(e)[:100]}</code>", message.chat.id, status_msg.message_id)

# बटन क्लिक पर ऑडियो भेजना (ताकि टेलीग्राम में ही प्ले हो सके)
@bot.callback_query_handler(func=lambda call: call.data.startswith("play_"))
def handle_play_callback(call):
    _, uid_str, idx = call.data.split("_")
    uid = int(uid_str)
    
    song_data = search_cache.get(uid, {}).get(idx)
    if not song_data:
        bot.answer_callback_query(call.id, "⚠️ यह लिस्ट पुरानी हो गई है, कृपया दोबारा सर्च करें।", show_alert=True)
        return

    bot.answer_callback_query(call.id, "🎧 गाना लोड हो रहा है...")
    threading.Thread(target=send_audio_stream, args=(call.message, song_data)).start()

def send_audio_stream(message, song_data):
    status = bot.send_message(message.chat.id, f"⏳ <b>लोड हो रहा है:</b> {song_data['title']}...")
    file_prefix = os.path.join(DOWNLOAD_DIR, f"audio_{message.chat.id}_{status.message_id}")
    
    ydl_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": f"{file_prefix}.%(ext)s",
        "quiet": True,
        "no_warnings": True,
        "max_filesize": 48 * 1024 * 1024,  # टेलीग्राम बॉट की 50MB लिमिट के अंदर रखने के लिए
    }
    
    downloaded_file = None
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(song_data["url"], download=True)
            files = glob.glob(f"{file_prefix}.*")
            if files:
                downloaded_file = files[0]

        if not downloaded_file:
            bot.edit_message_text("❌ ऑडियो फाइल बहुत बड़ी है (50MB से ज़्यादा) या उपलब्ध नहीं है।", message.chat.id, status.message_id)
            return

        bot.send_chat_action(message.chat.id, "upload_audio")
        with open(downloaded_file, "rb") as audio:
            bot.send_audio(
                message.chat.id,
                audio,
                title=info.get("title", song_data["title"]),
                performer=info.get("uploader", "Telegram Music Bot"),
                duration=info.get("duration"),
                caption="🎵 <b>यहीं टैप करके सुनें</b>"
            )
        bot.delete_message(message.chat.id, status.message_id)
    except Exception as e:
        bot.edit_message_text(f"❌ ऑडियो भेजने में त्रुटि: <code>{str(e)[:100]}</code>", message.chat.id, status.message_id)
    finally:
        clean_file(downloaded_file)

# YouTube और Instagram वीडियो डाउनलोड फंक्शन
def process_video_download(message, url):
    status = bot.reply_to(message, "⏳ <b>वीडियो प्रोसेस हो रहा है, कृपया प्रतीक्षा करें...</b>")
    file_prefix = os.path.join(DOWNLOAD_DIR, f"vid_{message.chat.id}_{status.message_id}")
    
    ydl_opts = {
        "format": "best[ext=mp4][filesize<48M]/best[ext=mp4]/best",
        "outtmpl": f"{file_prefix}.%(ext)s",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    
    downloaded_file = None
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            files = glob.glob(f"{file_prefix}.*")
            if files:
                downloaded_file = files[0]

        if not downloaded_file:
            bot.edit_message_text("❌ इस लिंक में कोई डाउनलोड करने लायक वीडियो नहीं मिला।", message.chat.id, status.message_id)
            return

        file_size_mb = os.path.getsize(downloaded_file) / (1024 * 1024)
        if file_size_mb > 49.5:
            bot.edit_message_text(f"⚠️ वीडियो का साइज <b>{file_size_mb:.1f} MB</b> है। टेलीग्राम बॉट अधिकतम 50MB तक की फाइल ही भेज सकता है।", message.chat.id, status.message_id)
            return

        bot.send_chat_action(message.chat.id, "upload_video")
        title = info.get("title", "Downloaded Video")[:200]
        
        with open(downloaded_file, "rb") as video:
            bot.send_video(
                message.chat.id,
                video,
                caption=f"🎬 <b>{title}</b>",
                supports_streaming=True
            )
        bot.delete_message(message.chat.id, status.message_id)
    except Exception as e:
        err_msg = str(e)
        if "Private" in err_msg or "login" in err_msg.lower():
            bot.edit_message_text("🔒 यह अकाउंट या स्टोरी प्राइवेट है, इसलिए इसे डाउनलोड नहीं किया जा सकता।", message.chat.id, status.message_id)
        else:
            bot.edit_message_text(f"❌ डाउनलोड विफल रहा: <code>{err_msg[:120]}</code>", message.chat.id, status.message_id)
    finally:
        clean_file(downloaded_file)

if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    print("Bot started successfully...")
    bot.infinity_polling(skip_pending=True)
