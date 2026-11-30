import asyncio
import csv
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import struct
import sys
import wave
from datetime import date, datetime, timedelta
import flet as ft

try:
    import winsound
except ImportError:
    winsound = None

try:
    import flet_audio as fa
except ImportError:
    fa = None

try:
    from flet_android_notifications import FletAndroidNotifications
except ImportError:
    FletAndroidNotifications = None


# ---------------- BACKEND ----------------

DATA_DIR = os.getenv("FLET_APP_STORAGE_DATA") or "."
os.makedirs(DATA_DIR, exist_ok=True)
ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
ICONS = ["🍛", "🚌", "🏠", "📚", "☕", "🛍️"]
VALID_STATUSES = ("paid", "due")
SETTINGS_FILE = "_app_settings.json"
AUTH_FILE = "_device_auth.json"

# Security settings — change these two values before pushing to your PRIVATE GitHub repo
APP_AUTH_SECRET = "SubhadipGhosh#ExpenseTracker@2026!Key"
ADMIN_PASSCODE = "Subhadip@2026"

DAILY_DUE_REMINDER_ID = 9001
DEFAULT_SETTINGS = {
    "sound_enabled": True,
    "haptic_enabled": True,
}


def _safe_nonneg_int(value, default=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return max(0, int(value))


def make_safe_filename(purpose_name):
    slug = re.sub(r"[^a-z0-9]+", "_", (purpose_name or "").strip().lower()).strip("_")
    return f"{slug}.json" if slug else None


def save_data(filename, data):
    """Atomic save: write to a temp file, then replace the real file."""
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, filename)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    os.replace(tmp_path, path)


def load_json_raw(filename):
    path = os.path.join(DATA_DIR, filename)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


# ---------------- DEVICE ACTIVATION SECURITY ----------------

def compute_activation_pin(device_id):
    """Derive a deterministic 4-digit activation PIN from a device's random ID using HMAC-SHA256."""
    digest = hmac.new(
        APP_AUTH_SECRET.encode("utf-8"),
        f"PIN:{str(device_id).strip()}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    code = int.from_bytes(digest[:4], "big") % 10000
    return f"{code:04d}"


def verify_admin_passcode(entered_passcode):
    return hmac.compare_digest((entered_passcode or "").strip(), ADMIN_PASSCODE)


def _compute_activation_signature(device_id, pin):
    return hmac.new(
        APP_AUTH_SECRET.encode("utf-8"),
        f"ACTIVATED:{device_id}:{pin}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def load_or_create_device_auth():
    """Load persistent device activation state, or generate a fresh random 4-digit Device ID on first install."""
    raw = load_json_raw(AUTH_FILE)
    if isinstance(raw, dict):
        dev_id = str(raw.get("device_id", "")).strip()
        if re.fullmatch(r"\d{4}", dev_id):
            expected_pin = compute_activation_pin(dev_id)
            expected_sig = _compute_activation_signature(dev_id, expected_pin)
            is_valid = (
                raw.get("activated") is True
                and isinstance(raw.get("signature"), str)
                and hmac.compare_digest(raw["signature"], expected_sig)
            )
            return {"device_id": dev_id, "activated": is_valid, "signature": raw.get("signature", "")}

    # Fresh install on this device: generate a cryptographically random 4-digit Device ID
    new_device_id = f"{secrets.randbelow(9000) + 1000:04d}"
    auth = {"device_id": new_device_id, "activated": False, "signature": ""}
    save_data(AUTH_FILE, auth)
    return auth


def verify_and_activate_device(device_id, entered_pin):
    """Verify the 4-digit PIN; if correct, permanently activate the app on this device."""
    cleaned_pin = (entered_pin or "").strip()
    expected_pin = compute_activation_pin(device_id)
    if not hmac.compare_digest(cleaned_pin, expected_pin):
        return False

    sig = _compute_activation_signature(device_id, expected_pin)
    save_data(
        AUTH_FILE,
        {
            "device_id": device_id,
            "activated": True,
            "signature": sig,
            "activated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
    )
    return True


def load_data(filename):
    data = load_json_raw(filename)
    if not isinstance(data, dict):
        return None

    if data.get("mode") not in ("budget", "normal"):
        data["mode"] = "normal"
    if not isinstance(data.get("expenses"), dict):
        data["expenses"] = {}
    data["monthly_budget"] = _safe_nonneg_int(data.get("monthly_budget"), 0)
    data["daily_plan"] = _safe_nonneg_int(data.get("daily_plan"), 0)
    if not isinstance(data.get("icon"), str) or not data.get("icon"):
        data["icon"] = "🍛"

    clean_expenses = {}
    for month_key, month_bucket in data["expenses"].items():
        if not isinstance(month_bucket, dict):
            continue
        clean_days = {}
        for day_key, entries in month_bucket.items():
            if not isinstance(entries, list):
                continue
            clean_entries = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                entry["item"] = str(entry.get("item") or "Expense").strip() or "Expense"
                entry["amount"] = _safe_nonneg_int(entry.get("amount"), 0)
                if entry.get("status") not in VALID_STATUSES:
                    entry["status"] = "paid"
                if "note" in entry and not isinstance(entry["note"], str):
                    entry["note"] = str(entry["note"])
                clean_entries.append(entry)
            if clean_entries:
                clean_days[day_key] = clean_entries
        if clean_days:
            clean_expenses[month_key] = clean_days
    data["expenses"] = clean_expenses
    return data


def load_settings():
    raw = load_json_raw(SETTINGS_FILE)
    merged = dict(DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        for key in DEFAULT_SETTINGS:
            if isinstance(raw.get(key), bool):
                merged[key] = raw[key]
    return merged


def save_settings(settings):
    clean = dict(DEFAULT_SETTINGS)
    for key in DEFAULT_SETTINGS:
        if isinstance(settings.get(key), bool):
            clean[key] = settings[key]
    save_data(SETTINGS_FILE, clean)
    return clean


def parse_amount(text, allow_zero=False):
    """Parse an integer amount; accepts commas, spaces and the ₹ sign."""
    cleaned = (text or "").replace(",", "").replace("₹", "").strip()
    if cleaned == "":
        raise ValueError("Empty amount")
    value = int(cleaned)
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError("Amount out of range")
    return value


def delete_purpose_file(filename):
    path = os.path.join(DATA_DIR, filename)
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def list_purposes():
    os.makedirs(DATA_DIR, exist_ok=True)
    purposes = []
    for fname in sorted(os.listdir(DATA_DIR)):
        if fname.endswith(".json") and not fname.startswith("_"):
            data = load_data(fname)
            if isinstance(data, dict) and data.get("purpose"):
                purposes.append((fname, data))
    return purposes


def shift_month(year, month, delta):
    month += delta
    if month < 1:
        return year - 1, 12
    if month > 12:
        return year + 1, 1
    return year, month


def get_month_breakdown(data, month_heading=None):
    if month_heading is None:
        month_heading = date.today().strftime("%B %Y")
    month_data = data.get("expenses", {}).get(month_heading, {})
    total = 0
    paid = 0
    due = 0
    paid_count = 0
    due_count = 0

    for entries in month_data.values():
        for entry in entries:
            amt = _safe_nonneg_int(entry.get("amount"), 0)
            status = entry.get("status", "paid")
            total += amt
            if status == "due":
                due += amt
                due_count += 1
            else:
                paid += amt
                paid_count += 1

    return {
        "total": total,
        "paid": paid,
        "due": due,
        "paid_count": paid_count,
        "due_count": due_count,
    }


def get_month_spent(data, month_heading=None):
    return get_month_breakdown(data, month_heading)["total"]


def add_expense_record(filename, data, item, amount, entry_date, note=""):
    """Add a new expense; every new expense starts as 'due' until marked paid."""
    month_heading = entry_date.strftime("%B %Y")
    day_heading = entry_date.strftime("%d %b %Y - %A")

    if month_heading not in data["expenses"]:
        data["expenses"][month_heading] = {}

    if day_heading not in data["expenses"][month_heading]:
        data["expenses"][month_heading][day_heading] = []

    record = {
        "item": item,
        "amount": amount,
        "status": "due",
    }
    clean_note = (note or "").strip()
    if clean_note:
        record["note"] = clean_note

    data["expenses"][month_heading][day_heading].append(record)
    save_data(filename, data)
    return record


def mark_expense_paid(filename, data, month_heading, day_heading, index):
    """Permanently mark a due expense as paid (one-way; cannot be reversed to due)."""
    month_bucket = data.get("expenses", {}).get(month_heading)
    if not month_bucket or day_heading not in month_bucket:
        return None
    entries = month_bucket[day_heading]
    if not (0 <= index < len(entries)):
        return None

    entry = entries[index]
    if entry.get("status") == "paid":
        return entry

    entry["status"] = "paid"
    entry["paid_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_data(filename, data)
    return entry


def delete_expense_record(filename, data, month_heading, day_heading, index):
    month_bucket = data.get("expenses", {}).get(month_heading)
    if not month_bucket or day_heading not in month_bucket:
        return False
    entries = month_bucket[day_heading]
    if not (0 <= index < len(entries)):
        return False
    entries.pop(index)
    if not entries:
        del month_bucket[day_heading]
    if not month_bucket:
        del data["expenses"][month_heading]
    save_data(filename, data)
    return True


def get_due_items():
    due_list = []
    for fname, data in list_purposes():
        purpose = data.get("purpose", fname)
        for days in data.get("expenses", {}).values():
            for entries in days.values():
                for entry in entries:
                    if entry.get("status", "paid") == "due":
                        due_list.append({
                            "filename": fname,
                            "purpose": purpose,
                            "item": entry.get("item", "Expense"),
                            "amount": _safe_nonneg_int(entry.get("amount"), 0),
                        })
    return due_list


def export_month_csv(filename, data, month_heading):
    """Export a tracker's monthly expenses to a clean CSV file in DATA_DIR. Returns None if empty."""
    month_data = data.get("expenses", {}).get(month_heading, {})
    if not month_data:
        return None

    os.makedirs(DATA_DIR, exist_ok=True)
    slug = os.path.splitext(filename)[0]
    month_slug = re.sub(r"[^a-z0-9]+", "_", month_heading.lower()).strip("_")
    csv_name = f"{slug}_{month_slug}.csv"
    csv_path = os.path.join(DATA_DIR, csv_name)

    sorted_days = sorted(month_data.items(), key=lambda pair: sort_day_key(pair[0]))
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Date", "Item", "Amount (INR)", "Status", "Note", "Paid At"])
        for day_heading, entries in sorted_days:
            for entry in entries:
                writer.writerow([
                    day_heading,
                    entry.get("item", ""),
                    _safe_nonneg_int(entry.get("amount"), 0),
                    entry.get("status", "paid").upper(),
                    entry.get("note", ""),
                    entry.get("paid_at", ""),
                ])
    return csv_name


def sort_day_key(day_heading):
    try:
        return datetime.strptime(day_heading, "%d %b %Y - %A")
    except ValueError:
        return datetime.min


# ---------------- SOOTHING SOUND ENGINE ----------------

SAMPLE_RATE = 22050
SOUND_VERSION_MARKER = ".soothing_v2"

SOUND_RECIPES = {
    "tap": [
        ((520.0,), 0.00, 0.055, 0.16),
    ],
    "create": [
        ((523.25,), 0.00, 0.18, 0.18),
        ((659.25,), 0.07, 0.20, 0.18),
        ((783.99, 1046.50), 0.14, 0.30, 0.16),
    ],
    "add_paid": [
        ((587.33,), 0.00, 0.16, 0.18),
        ((880.00, 1174.66), 0.075, 0.32, 0.17),
    ],
    "add_due": [
        ((440.00,), 0.00, 0.16, 0.16),
        ((523.25,), 0.08, 0.22, 0.15),
    ],
    "delete": [
        ((392.00,), 0.00, 0.13, 0.15),
        ((293.66,), 0.07, 0.20, 0.14),
    ],
    "error": [
        ((261.63,), 0.00, 0.12, 0.16),
        ((220.00,), 0.09, 0.16, 0.15),
    ],
    "splash": [
        ((261.63, 392.00), 0.00, 0.65, 0.14),
        ((329.63, 523.25), 0.20, 0.75, 0.13),
    ],
}


def _synth_soothing_chime(notes):
    """Synthesize warm, soothing bell/marimba PCM samples with soft cosine envelopes."""
    total_dur = max(start + dur for _, start, dur, _ in notes) + 0.04
    total_samples = max(1, int(SAMPLE_RATE * total_dur))
    buf = [0.0] * total_samples

    for freqs, start_s, dur_s, gain in notes:
        start_idx = int(start_s * SAMPLE_RATE)
        count = max(1, int(dur_s * SAMPLE_RATE))
        attack_n = max(1, int(SAMPLE_RATE * 0.016))
        release_n = max(1, int(SAMPLE_RATE * 0.045))
        per_voice = gain / max(1, len(freqs))

        for i in range(count):
            pos = start_idx + i
            if pos >= total_samples:
                break
            t = i / count
            sec = i / SAMPLE_RATE
            attack = 0.5 * (1.0 - math.cos(math.pi * min(1.0, i / attack_n)))
            decay = math.exp(-3.6 * t)
            tail = 0.5 * (1.0 - math.cos(math.pi * min(1.0, (count - 1 - i) / release_n)))
            env = attack * decay * tail

            val = 0.0
            for f in freqs:
                val += math.sin(2.0 * math.pi * f * sec) + 0.12 * math.sin(4.0 * math.pi * f * sec) * math.exp(-6.0 * t)
            buf[pos] += val * env * per_voice

    return [max(-0.95, min(0.95, s)) for s in buf]


def _write_wav(filepath, samples):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with wave.open(filepath, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for s in samples:
            frames.extend(struct.pack("<h", int(s * 32767)))
        wf.writeframes(bytes(frames))


def ensure_sound_assets(assets_dir):
    """Generate soothing WAV sound effects inside assets/sounds/ without touching logo.png."""
    sounds_dir = os.path.join(assets_dir, "sounds")
    paths = {}
    try:
        os.makedirs(sounds_dir, exist_ok=True)
    except OSError:
        return paths

    marker_path = os.path.join(sounds_dir, SOUND_VERSION_MARKER)
    needs_regen = not os.path.exists(marker_path)

    for name, notes in SOUND_RECIPES.items():
        path = os.path.join(sounds_dir, f"{name}.wav")
        try:
            if needs_regen or not os.path.exists(path):
                _write_wav(path, _synth_soothing_chime(notes))
            paths[name] = path
        except OSError:
            pass

    if needs_regen:
        try:
            with open(marker_path, "w", encoding="utf-8") as f:
                f.write("v2")
        except OSError:
            pass

    return paths


class SoundManager:
    """Cross-platform UI sound effects & haptic manager for Flet desktop and mobile."""

    def __init__(self, page, assets_dir, enabled=True, haptic_enabled=True):
        self.page = page
        self.assets_dir = assets_dir
        self.enabled = enabled
        self.haptic_enabled = haptic_enabled
        self.sound_paths = ensure_sound_assets(assets_dir)
        self._audio_controls = {}
        self._haptic = None

    def attach(self, haptic_control=None):
        self._haptic = haptic_control
        if fa is not None:
            for name in SOUND_RECIPES:
                try:
                    ctrl = fa.Audio(src=f"sounds/{name}.wav", autoplay=False, volume=0.75)
                    if hasattr(self.page, "services"):
                        self.page.services.append(ctrl)
                    else:
                        self.page.overlay.append(ctrl)
                    self._audio_controls[name] = ctrl
                except Exception:
                    pass

    def _trigger_haptic(self, sound_name):
        if not self.haptic_enabled or self._haptic is None:
            return
        try:
            async def _vibrate():
                if sound_name in ("add_paid", "create"):
                    await self._haptic.light_impact()
                elif sound_name in ("delete", "error"):
                    await self._haptic.medium_impact()
                else:
                    await self._haptic.selection_click()

            self.page.run_task(_vibrate)
        except Exception:
            pass

    def _play_windows_fallback(self, name):
        path = self.sound_paths.get(name)
        if path and winsound is not None and sys.platform.startswith("win"):
            try:
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            except Exception:
                pass

    def play(self, name="tap"):
        self._trigger_haptic(name)
        if not self.enabled:
            return

        if name in self._audio_controls:
            ctrl = self._audio_controls[name]

            async def _play_flet_audio():
                try:
                    await ctrl.seek(0)
                    await ctrl.play()
                except Exception:
                    self._play_windows_fallback(name)

            try:
                self.page.run_task(_play_flet_audio)
                return
            except Exception:
                pass

        self._play_windows_fallback(name)


# ---------------- FRONTEND ----------------

async def main(page: ft.Page):
    page.title = "Expense Tracker"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#05070A"
    page.window.width = 390
    page.window.height = 780
    page.window.min_width = 320
    MOBILE_PADDING = ft.Padding.only(left=18, right=18, top=14, bottom=10)
    page.padding = 0
    page.horizontal_alignment = ft.CrossAxisAlignment.STRETCH

    settings = load_settings()

    haptic = None
    try:
        haptic = ft.HapticFeedback()
        page.services.append(haptic)
    except Exception:
        haptic = None

    sound = SoundManager(
        page=page,
        assets_dir=ASSETS_DIR,
        enabled=settings.get("sound_enabled", True),
        haptic_enabled=settings.get("haptic_enabled", True),
    )
    sound.attach(haptic_control=haptic)

    # Native Android Device Notifications service (direct to device, no in-app tab/icon)
    android_notifier = None
    if FletAndroidNotifications is not None:
        try:
            android_notifier = FletAndroidNotifications()
            page.services.append(android_notifier)
        except Exception:
            android_notifier = None

    android_notif_seq = {"id": 100}
    android_perm_requested = {"done": False}
    secret_tap_state = {"count": 0, "last_tap": None}
    admin_lock_state = {"fails": 0, "locked_until": None}

    async def ensure_android_notif_permission():
        if android_notifier is None:
            return False
        try:
            if not android_perm_requested["done"]:
                android_perm_requested["done"] = True
                await android_notifier.request_permissions()
            return await android_notifier.are_notifications_enabled()
        except Exception:
            return True

    async def send_device_notification(title, body):
        """Send a native Android notification directly to the device notification bar."""
        if android_notifier is None:
            return
        try:
            await ensure_android_notif_permission()
            android_notif_seq["id"] += 1
            await android_notifier.show_notification(
                notification_id=android_notif_seq["id"],
                title=title,
                body=body,
                channel_id="expense_tracker_alerts",
                channel_name="Expense Tracker Alerts",
                channel_description="Payment updates, due reminders, and budget alerts",
                importance="high",
            )
        except Exception:
            pass

    async def sync_daily_device_due_reminder():
        """Schedule a daily 8:00 PM Android device reminder when due expenses exist."""
        if android_notifier is None:
            return
        try:
            due_items = get_due_items()
            if not due_items:
                await android_notifier.cancel(DAILY_DUE_REMINDER_ID)
                return

            await ensure_android_notif_permission()
            total_due = sum(d["amount"] for d in due_items)
            count = len(due_items)
            now = datetime.now()
            next_run = now.replace(hour=20, minute=0, second=0, microsecond=0)
            if next_run <= now:
                next_run += timedelta(days=1)

            await android_notifier.schedule_notification(
                notification_id=DAILY_DUE_REMINDER_ID,
                title=f"{count} Due Payment{'s' if count > 1 else ''} Pending",
                body=f"You have ₹{total_due:,} in unpaid expenses. Open Expense Tracker to verify.",
                scheduled_time=next_run,
                match_date_time_components="time",
                channel_id="expense_tracker_reminders",
                channel_name="Due Payment Reminders",
                channel_description="Daily reminders for unpaid due expenses",
                importance="high",
            )
        except Exception:
            pass

    def notify_budget_threshold_crossed(data, month_heading, prev_spent, new_spent):
        """Notify once when spending crosses 80% or 100% of the monthly budget."""
        if data.get("mode") != "budget" or data.get("monthly_budget", 0) <= 0:
            return
        budget = data["monthly_budget"]
        prev_ratio = prev_spent / budget
        new_ratio = new_spent / budget
        if prev_ratio < 1.0 <= new_ratio:
            over = new_spent - budget
            page.run_task(
                send_device_notification,
                f"{data['purpose']}: Budget Exceeded",
                f"Spent ₹{new_spent:,} of ₹{budget:,} (₹{over:,} over limit) in {month_heading}.",
            )
        elif prev_ratio < 0.80 <= new_ratio:
            pct = int(new_ratio * 100)
            page.run_task(
                send_device_notification,
                f"{data['purpose']}: {pct}% Budget Used",
                f"₹{budget - new_spent:,} remaining out of ₹{budget:,} for {month_heading}.",
            )

    def close_dialog(dlg=None, play_sound=True):
        """Guaranteed close for any AlertDialog across all Flet versions."""
        if play_sound:
            sound.play("tap")
        popped = None
        if hasattr(page, "pop_dialog"):
            try:
                popped = page.pop_dialog()
            except Exception:
                pass
        if dlg is not None and popped is not dlg:
            if hasattr(page, "close"):
                try:
                    page.close(dlg)
                except Exception:
                    pass
            try:
                dlg.open = False
            except Exception:
                pass
        page.update()

    # -------- SECRET ADMIN PANEL (7 taps on footer credit) --------
    def open_secret_admin_panel():
        sound.play("tap")
        current_auth = load_or_create_device_auth()
        unlocked = {"ok": False}

        pass_field = ft.TextField(
            label="Admin Passcode",
            password=True,
            can_reveal_password=True,
            border_color="#1E3A5F",
            focused_border_color="#00D4FF",
        )
        dev_id_field = ft.TextField(
            label="Friend's 4-Digit Device ID",
            hint_text="e.g., 4829",
            max_length=4,
            keyboard_type=ft.KeyboardType.NUMBER,
            border_color="#1E3A5F",
            focused_border_color="#00D4FF",
            visible=False,
        )
        pin_result_box = ft.Container(
            visible=False,
            bgcolor="#071525",
            border=ft.Border.all(1.2, "#00D4FF"),
            border_radius=14,
            padding=ft.Padding.symmetric(horizontal=16, vertical=10),
            alignment=ft.Alignment.CENTER,
            content=ft.Column(
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=2,
                controls=[
                    ft.Text("LIFETIME ACTIVATION PIN", size=10, color="#64748B", weight=ft.FontWeight.BOLD),
                    ft.Text("", size=26, weight=ft.FontWeight.BOLD, color="#38F2FF", style=ft.TextStyle(letter_spacing=3)),
                ],
            ),
        )
        pin_result_text = pin_result_box.content.controls[1]
        status_text = ft.Text("", color="#FB7185", size=12)

        dlg_box = [None]
        action_btn = ft.Button(content="Verify Admin", bgcolor="#00D4FF", color="#05070A")
        self_unlock_btn = ft.TextButton(
            "Activate This Device Now",
            visible=False,
        )

        async def activate_this_device_click(ev):
            dev_id = current_auth["device_id"]
            my_pin = compute_activation_pin(dev_id)
            verify_and_activate_device(dev_id, my_pin)
            sound.play("create")
            close_dialog(dlg_box[0], play_sound=False)
            await asyncio.sleep(0.05)
            show_hub()
            page.run_task(sync_daily_device_due_reminder)

        self_unlock_btn.on_click = activate_this_device_click

        def admin_action_click(ev):
            now = datetime.now()
            if not unlocked["ok"]:
                if admin_lock_state["locked_until"] and now < admin_lock_state["locked_until"]:
                    secs = int((admin_lock_state["locked_until"] - now).total_seconds()) + 1
                    sound.play("error")
                    status_text.color = "#FB7185"
                    status_text.value = f"Locked. Try again in {secs}s."
                    page.update()
                    return

                if not verify_admin_passcode(pass_field.value):
                    admin_lock_state["fails"] += 1
                    sound.play("error")
                    status_text.color = "#FB7185"
                    if admin_lock_state["fails"] >= 5:
                        admin_lock_state["fails"] = 0
                        admin_lock_state["locked_until"] = now + timedelta(seconds=15)
                        status_text.value = "Wrong passcode. Locked for 15s."
                    else:
                        status_text.value = "Incorrect admin passcode."
                    pass_field.value = ""
                    page.update()
                    return

                # Admin unlocked
                admin_lock_state["fails"] = 0
                unlocked["ok"] = True
                sound.play("create")
                pass_field.visible = False
                dev_id_field.visible = True
                self_unlock_btn.visible = not current_auth["activated"]
                action_btn.content = "Generate PIN"
                status_text.color = "#34D399"
                status_text.value = "Admin verified. Enter any 4-digit Device ID."
                page.update()
                return

            # Generate PIN for the entered Device ID
            entered_id = (dev_id_field.value or "").strip()
            if not re.fullmatch(r"\d{4}", entered_id):
                sound.play("error")
                status_text.color = "#FB7185"
                status_text.value = "Enter a valid 4-digit Device ID."
                pin_result_box.visible = False
                page.update()
                return

            generated_pin = compute_activation_pin(entered_id)
            sound.play("add_paid")
            pin_result_text.value = " ".join(generated_pin)
            pin_result_box.visible = True
            status_text.color = "#34D399"
            status_text.value = f"PIN ready for Device ID {entered_id}."
            page.update()

        action_btn.on_click = admin_action_click

        def cancel_click(ev):
            close_dialog(dlg_box[0])

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor="#0D141F",
            title=ft.Text("Admin PIN Generator", weight=ft.FontWeight.BOLD),
            content=ft.Column(
                tight=True,
                spacing=10,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    pass_field,
                    dev_id_field,
                    pin_result_box,
                    self_unlock_btn,
                    status_text,
                ],
            ),
            actions=[
                ft.TextButton("Cancel", on_click=cancel_click),
                action_btn,
            ],
        )
        dlg_box[0] = dlg
        page.show_dialog(dlg)

    def handle_secret_footer_tap(ev):
        now = datetime.now()
        last = secret_tap_state["last_tap"]
        if last is None or (now - last).total_seconds() > 3.5:
            secret_tap_state["count"] = 1
        else:
            secret_tap_state["count"] += 1
        secret_tap_state["last_tap"] = now

        if secret_tap_state["count"] >= 7:
            secret_tap_state["count"] = 0
            secret_tap_state["last_tap"] = None
            open_secret_admin_panel()

    def neon_pill_fab(label, on_click):
        return ft.FloatingActionButton(
            width=184,
            height=48,
            bgcolor="#00D4FF",
            foreground_color="#05070A",
            shape=ft.RoundedRectangleBorder(radius=16),
            on_click=on_click,
            content=ft.Row(
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Icon(ft.Icons.ADD, size=18, color="#05070A"),
                    ft.Text(
                        label,
                        size=13.5,
                        weight=ft.FontWeight.BOLD,
                        color="#05070A",
                        no_wrap=True,
                    ),
                ],
            ),
        )

    def sound_toggle_button(on_toggled=None):
        is_on = settings.get("sound_enabled", True)

        def toggle_sound(ev):
            new_val = not settings.get("sound_enabled", True)
            settings["sound_enabled"] = new_val
            save_settings(settings)
            sound.enabled = new_val
            if new_val:
                sound.play("tap")
            if on_toggled:
                on_toggled()

        return ft.IconButton(
            icon=ft.Icons.VOLUME_UP_ROUNDED if is_on else ft.Icons.VOLUME_OFF_ROUNDED,
            icon_color="#38F2FF" if is_on else "#64748B",
            icon_size=20,
            width=36,
            height=36,
            padding=0,
            tooltip="Sound On" if is_on else "Sound Off",
            on_click=toggle_sound,
        )

    def footer_credit():
        return ft.Container(
            padding=ft.Padding.only(top=6, left=2, bottom=2),
            on_click=handle_secret_footer_tap,
            content=ft.Text(
                "Created by Subhadip Ghosh",
                size=11,
                color="#64748B",
                style=ft.TextStyle(letter_spacing=0.6),
            ),
        )

    def animate_view_in(container):
        """Smoothly fade and glide a screen container into view."""
        async def _run():
            await asyncio.sleep(0.015)
            if getattr(container, "page", None) is None:
                return
            container.opacity = 1.0
            container.offset = ft.Offset(0, 0)
            container.scale = 1.0
            try:
                container.update()
            except Exception:
                pass

        page.run_task(_run)

    def build_mobile_view(route, controls, fab=None):
        """Wrap view controls inside SafeArea with smooth entry transition."""
        animated_body = ft.Container(
            expand=True,
            opacity=0.0,
            scale=0.985,
            offset=ft.Offset(0, 0.025),
            animate_opacity=ft.Animation(260, ft.AnimationCurve.EASE_OUT_CUBIC),
            animate_offset=ft.Animation(280, ft.AnimationCurve.EASE_OUT_CUBIC),
            animate_scale=ft.Animation(260, ft.AnimationCurve.EASE_OUT_CUBIC),
            content=ft.Column(
                expand=True,
                spacing=0,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                controls=controls,
            ),
        )
        view = ft.View(
            route=route,
            bgcolor="#05070A",
            padding=0,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            floating_action_button=fab,
            floating_action_button_location=ft.FloatingActionButtonLocation.END_FLOAT,
            controls=[
                ft.SafeArea(
                    expand=True,
                    minimum_padding=MOBILE_PADDING,
                    content=animated_body,
                )
            ],
        )
        return view, animated_body

    # -------- ONE-TIME DEVICE ACTIVATION SCREEN --------
    def show_activation_screen(device_id):
        attempts = {"count": 0, "locked_until": None}

        pin_field = ft.TextField(
            label="Enter 4-Digit Activation PIN",
            hint_text="••••",
            max_length=4,
            keyboard_type=ft.KeyboardType.NUMBER,
            text_align=ft.TextAlign.CENTER,
            text_style=ft.TextStyle(size=22, weight=ft.FontWeight.BOLD, letter_spacing=8, color="#FFFFFF"),
            border_color="#1E3A5F",
            focused_border_color="#00D4FF",
        )
        error_text = ft.Text("", color="#FB7185", size=12, text_align=ft.TextAlign.CENTER)

        async def unlock_click(ev):
            now = datetime.now()
            if attempts["locked_until"] and now < attempts["locked_until"]:
                secs = int((attempts["locked_until"] - now).total_seconds()) + 1
                sound.play("error")
                error_text.value = f"Too many attempts. Try again in {secs}s."
                page.update()
                return

            entered = (pin_field.value or "").strip()
            if not re.fullmatch(r"\d{4}", entered):
                sound.play("error")
                error_text.value = "Enter a valid 4-digit PIN."
                page.update()
                return

            if verify_and_activate_device(device_id, entered):
                sound.play("create")
                error_text.value = ""
                await asyncio.sleep(0.08)
                show_hub()
                page.run_task(sync_daily_device_due_reminder)
                return

            attempts["count"] += 1
            sound.play("error")
            if attempts["count"] >= 5:
                attempts["count"] = 0
                attempts["locked_until"] = datetime.now() + timedelta(seconds=15)
                error_text.value = "Incorrect PIN. Locked for 15 seconds."
            else:
                error_text.value = "Incorrect PIN. Ask Subhadip for your device PIN."
            pin_field.value = ""
            page.update()

        card = ft.Container(
            gradient=ft.LinearGradient(colors=["#111D2E", "#0A1019"]),
            border=ft.Border.all(1, "#00D4FF"),
            border_radius=22,
            padding=22,
            shadow=[ft.BoxShadow(blur_radius=24, spread_radius=0, color="#2400D4FF")],
            content=ft.Column(
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=14,
                controls=[
                    ft.Container(
                        width=56,
                        height=56,
                        gradient=ft.LinearGradient(colors=["#142C44", "#0C1826"]),
                        border=ft.Border.all(1.2, "#00D4FF"),
                        border_radius=18,
                        alignment=ft.Alignment.CENTER,
                        shadow=ft.BoxShadow(blur_radius=16, color="#3300D4FF"),
                        content=ft.Icon(ft.Icons.LOCK_OUTLINE_ROUNDED, size=28, color="#38F2FF"),
                    ),
                    ft.Text(
                        "Device Activation",
                        size=21,
                        weight=ft.FontWeight.BOLD,
                        color="#F8FAFC",
                        text_align=ft.TextAlign.CENTER,
                        style=ft.TextStyle(
                            letter_spacing=0.8,
                            shadow=[ft.BoxShadow(blur_radius=14, color="#8800E5FF")],
                        ),
                    ),
                    ft.Text(
                        "Send this Device ID to Subhadip to receive your one-time lifetime activation PIN.",
                        size=12.5,
                        color="#94A3B8",
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Container(
                        width=200,
                        bgcolor="#071525",
                        border=ft.Border.all(1.2, "#00D4FF"),
                        border_radius=14,
                        padding=ft.Padding.symmetric(horizontal=16, vertical=10),
                        alignment=ft.Alignment.CENTER,
                        content=ft.Column(
                            tight=True,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=2,
                            controls=[
                                ft.Text("YOUR DEVICE ID", size=10, color="#64748B", weight=ft.FontWeight.BOLD),
                                ft.Text(
                                    " ".join(device_id),
                                    size=26,
                                    weight=ft.FontWeight.BOLD,
                                    color="#38F2FF",
                                    style=ft.TextStyle(
                                        letter_spacing=2,
                                        shadow=[ft.BoxShadow(blur_radius=12, color="#6600E5FF")],
                                    ),
                                ),
                            ],
                        ),
                    ),
                    pin_field,
                    error_text,
                    ft.Button(
                        content="Unlock App",
                        width=220,
                        height=46,
                        bgcolor="#00D4FF",
                        color="#05070A",
                        on_click=unlock_click,
                    ),
                ],
            ),
        )

        auth_view, animated_body = build_mobile_view(
            route="/activate",
            controls=[
                ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.CENTER,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[card],
                ),
                footer_credit(),
            ],
        )
        page.views.clear()
        page.views.append(auth_view)
        page.update()
        animate_view_in(animated_body)

    # -------- HORROR SPLASH SCREEN --------
    async def show_splash():
        page.controls.clear()
        page.floating_action_button = None
        page.padding = 0
        page.bgcolor = "#030002"

        dark_aura = ft.Container(
            left=0,
            top=0,
            right=0,
            bottom=0,
            gradient=ft.RadialGradient(
                colors=["#3B000A", "#100004", "#020001"],
                radius=1.05,
            ),
            opacity=0.0,
            animate_opacity=ft.Animation(450, ft.AnimationCurve.EASE_IN_OUT),
        )

        ghost_box = ft.Container(
            width=205,
            height=205,
            border_radius=120,
            alignment=ft.Alignment.CENTER,
            scale=0.25,
            opacity=0.0,
            rotate=0.0,
            shadow=[
                ft.BoxShadow(blur_radius=55, spread_radius=6, color="#99FF0022"),
                ft.BoxShadow(blur_radius=30, spread_radius=2, color="#6600F0FF"),
            ],
            animate_scale=ft.Animation(750, ft.AnimationCurve.EASE_OUT_BACK),
            animate_opacity=ft.Animation(550, ft.AnimationCurve.EASE_IN),
            animate_rotation=ft.Animation(240, ft.AnimationCurve.EASE_IN_OUT),
            content=ft.Image(src="logo.png", width=195, height=195, error_content=ft.Text("👻", size=100, text_align=ft.TextAlign.CENTER)),
        )

        title_text = ft.Text(
            "EXPENSE TRACKER",
            size=23,
            text_align=ft.TextAlign.CENTER,
            weight=ft.FontWeight.BOLD,
            color="#FF1E3C",
            opacity=0.0,
            animate_opacity=ft.Animation(550, ft.AnimationCurve.EASE_IN),
            style=ft.TextStyle(
                letter_spacing=2.2,
                shadow=[
                    ft.BoxShadow(blur_radius=22, color="#FF0022"),
                    ft.BoxShadow(blur_radius=8, color="#00F0FF"),
                ],
            ),
        )

        credit_text = ft.Text(
            "Created by Subhadip Ghosh",
            size=13,
            color="#CBD5E1",
            opacity=0.0,
            animate_opacity=ft.Animation(600, ft.AnimationCurve.EASE_IN),
            style=ft.TextStyle(
                letter_spacing=1.4,
                shadow=[ft.BoxShadow(blur_radius=10, color="#88FF0022")],
            ),
        )

        center_col = ft.Container(
            left=0,
            top=0,
            right=0,
            bottom=0,
            content=ft.SafeArea(
                expand=True,
                minimum_padding=ft.Padding.symmetric(vertical=32, horizontal=20),
                content=ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(height=16),
                        ft.Column(
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=18,
                            controls=[ghost_box, title_text],
                        ),
                        credit_text,
                    ],
                ),
            ),
        )

        page.add(ft.Stack(expand=True, controls=[dark_aura, center_col]))
        page.update()

        # Stage 1 (0.0s - 0.95s): Ghost pops up out of the dark
        await asyncio.sleep(0.08)
        sound.play("splash")
        dark_aura.opacity = 0.90
        ghost_box.scale = 1.0
        ghost_box.opacity = 1.0
        title_text.opacity = 1.0
        credit_text.opacity = 1.0
        page.update()
        await asyncio.sleep(0.90)

        # Stage 2 (0.95s - 2.0s): Ghost comes straight out of the screen
        ghost_box.animate_scale = ft.Animation(950, ft.AnimationCurve.EASE_IN_EXPO)
        ghost_box.scale = 2.6
        ghost_box.rotate = -0.06
        page.update()
        await asyncio.sleep(0.45)

        ghost_box.rotate = 0.06
        page.update()
        await asyncio.sleep(0.50)

        # Stage 3 (2.0s - 2.45s): Smooth fade right into the app
        ghost_box.animate_scale = ft.Animation(380, ft.AnimationCurve.EASE_OUT)
        ghost_box.animate_opacity = ft.Animation(380, ft.AnimationCurve.EASE_OUT)
        ghost_box.scale = 3.5
        ghost_box.opacity = 0.0
        title_text.opacity = 0.0
        credit_text.opacity = 0.0
        dark_aura.opacity = 0.0
        page.update()
        await asyncio.sleep(0.42)

        page.bgcolor = "#05070A"
        auth = load_or_create_device_auth()
        if not auth["activated"]:
            show_activation_screen(auth["device_id"])
            return

        show_hub()
        page.run_task(sync_daily_device_due_reminder)

    # -------- SCREEN 1: PURPOSE HUB --------
    def show_hub(e=None):
        month_heading = date.today().strftime("%B %Y")

        header = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Column(
                    spacing=4,
                    expand=True,
                    controls=[
                        ft.Text(
                            "My Trackers",
                            size=24,
                            weight=ft.FontWeight.BOLD,
                            color="#F8FAFC",
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            style=ft.TextStyle(
                                letter_spacing=1.2,
                                shadow=[
                                    ft.BoxShadow(blur_radius=18, color="#AA00E5FF"),
                                    ft.BoxShadow(blur_radius=6, color="#6638BDF8"),
                                ],
                            ),
                        ),
                        ft.Container(
                            width=54,
                            height=3,
                            border_radius=99,
                            gradient=ft.LinearGradient(colors=["#00F0FF", "#6366F1"]),
                            shadow=ft.BoxShadow(blur_radius=10, color="#9900E5FF"),
                        ),
                        ft.Text("Personal expense manager", size=11.5, color="#7C8FA6"),
                    ],
                ),
                ft.Row(
                    spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        sound_toggle_button(on_toggled=show_hub),
                        ft.Container(
                            gradient=ft.LinearGradient(colors=["#0E2238", "#0A121E"]),
                            border=ft.Border.all(1, "#00D4FF"),
                            border_radius=14,
                            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                            shadow=ft.BoxShadow(blur_radius=14, color="#3300D4FF"),
                            content=ft.Text(month_heading, size=11, color="#38F2FF", weight=ft.FontWeight.BOLD),
                        ),
                    ],
                ),
            ],
        )

        def confirm_delete_purpose(filename, purpose_name):
            sound.play("tap")
            dlg_box = [None]

            async def do_delete(ev):
                delete_purpose_file(filename)
                sound.play("delete")
                close_dialog(dlg_box[0], play_sound=False)
                await asyncio.sleep(0.05)
                page.run_task(sync_daily_device_due_reminder)
                show_hub()

            def cancel_click(ev):
                close_dialog(dlg_box[0])

            dlg = ft.AlertDialog(
                modal=True,
                bgcolor="#0D141F",
                title=ft.Text("Delete Tracker?", weight=ft.FontWeight.BOLD),
                content=ft.Text(
                    f"Delete '{purpose_name}' and all its saved expenses? This cannot be undone.",
                    color="#94A3B8",
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=cancel_click),
                    ft.Button(content="Delete", bgcolor="#F43F5E", color="#FFFFFF", on_click=do_delete),
                ],
            )
            dlg_box[0] = dlg
            page.show_dialog(dlg)

        cards = ft.Column(spacing=14, scroll=ft.ScrollMode.AUTO, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        saved = list_purposes()

        if not saved:
            cards.controls.append(
                ft.Container(
                    bgcolor="#0D141F",
                    border=ft.Border.all(1, "#1E293B"),
                    border_radius=20,
                    padding=28,
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text(
                        "No trackers yet. Tap + New Purpose below.",
                        color="#64748B",
                        text_align=ft.TextAlign.CENTER,
                    ),
                )
            )
        else:
            for fname, data in saved:
                is_budget = data["mode"] == "budget"
                breakdown = get_month_breakdown(data, month_heading)
                spent = breakdown["total"]
                icon_char = data.get("icon", "🍛")

                if is_budget and data.get("daily_plan", 0) > 0:
                    subtitle_text = f"Daily plan: ₹{data['daily_plan']:,}/day"
                elif is_budget:
                    subtitle_text = "Monthly budget"
                else:
                    subtitle_text = "Expense log"

                badge = ft.Container(
                    bgcolor="#072C3D" if is_budget else "#162032",
                    border=ft.Border.all(1, "#00E5FF" if is_budget else "#475569"),
                    border_radius=12,
                    padding=ft.Padding.symmetric(horizontal=9, vertical=2),
                    shadow=ft.BoxShadow(blur_radius=10, color="#3300E5FF" if is_budget else "#00000000"),
                    content=ft.Text(
                        "BUDGET" if is_budget else "NORMAL",
                        size=10,
                        weight=ft.FontWeight.BOLD,
                        color="#38F2FF" if is_budget else "#CBD5E1",
                    ),
                )

                if is_budget:
                    budget = data["monthly_budget"]
                    left = budget - spent
                    pct = min(1.0, spent / budget) if budget > 0 else 0
                    bar_color = "#F43F5E" if pct >= 0.90 else "#00D4FF"
                    bottom_section = ft.Column(
                        spacing=8,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        size=12,
                                        color="#94A3B8",
                                        expand=True,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                        spans=[
                                            ft.TextSpan("Spent "),
                                            ft.TextSpan(
                                                f"₹{spent:,}",
                                                style=ft.TextStyle(color="#FFFFFF", weight=ft.FontWeight.BOLD),
                                            ),
                                            ft.TextSpan(f" of ₹{budget:,}"),
                                        ],
                                    ),
                                    ft.Text(
                                        f"₹{left:,} left" if left >= 0 else f"₹{abs(left):,} over",
                                        size=12,
                                        weight=ft.FontWeight.BOLD,
                                        color="#34D399" if left >= 0 else "#FB7185",
                                    ),
                                ],
                            ),
                            ft.ProgressBar(value=pct, color=bar_color, bgcolor="#05070A", height=6, border_radius=8),
                        ],
                    )
                else:
                    bottom_section = ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(f"{month_heading} total", size=12, color="#94A3B8"),
                            ft.Text(f"₹{spent:,}", size=15, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                        ],
                    )

                due_line = (
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.Text(f"✓ Paid: ₹{breakdown['paid']:,}", size=11, color="#34D399"),
                            ft.Text(
                                f"⏳ Due: ₹{breakdown['due']:,} ({breakdown['due_count']})",
                                size=11,
                                weight=ft.FontWeight.BOLD,
                                color="#FBBF24",
                            ),
                        ],
                    )
                    if breakdown["due_count"] > 0
                    else ft.Container(visible=False)
                )

                def make_card_hover(ev):
                    try:
                        hovered = ev.data == "true"
                        ev.control.border = ft.Border.all(1.2, "#00F0FF" if hovered else "#1E3F63")
                        ev.control.scale = 1.01 if hovered else 1.0
                        ev.control.shadow = [
                            ft.BoxShadow(
                                blur_radius=24 if hovered else 16,
                                spread_radius=1 if hovered else 0,
                                color="#3300E5FF" if hovered else "#1800D4FF",
                            ),
                        ]
                        ev.control.update()
                    except Exception:
                        pass

                card = ft.Container(
                    gradient=ft.LinearGradient(colors=["#111D2E", "#0A1019"]),
                    border=ft.Border.all(1, "#1E3F63"),
                    border_radius=20,
                    padding=16,
                    ink=True,
                    scale=1.0,
                    animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
                    animate_scale=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
                    shadow=[ft.BoxShadow(blur_radius=16, spread_radius=0, color="#1800D4FF")],
                    on_hover=make_card_hover,
                    on_click=lambda ev, f=fname: (sound.play("tap"), show_tracker(f)),
                    content=ft.Column(
                        spacing=12,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.START,
                                controls=[
                                    ft.Row(
                                        spacing=12,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        expand=True,
                                        controls=[
                                            ft.Container(
                                                width=44,
                                                height=44,
                                                gradient=ft.LinearGradient(colors=["#142C44", "#0C1826"]),
                                                border=ft.Border.all(1, "#00D4FF"),
                                                border_radius=14,
                                                alignment=ft.Alignment.CENTER,
                                                shadow=ft.BoxShadow(blur_radius=12, color="#2E00D4FF"),
                                                content=ft.Text(icon_char, size=20),
                                            ),
                                            ft.Column(
                                                spacing=4,
                                                horizontal_alignment=ft.CrossAxisAlignment.START,
                                                expand=True,
                                                controls=[
                                                    ft.Row(
                                                        spacing=6,
                                                        run_spacing=4,
                                                        wrap=True,
                                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                                        controls=[
                                                            ft.Text(
                                                                data["purpose"],
                                                                size=16,
                                                                weight=ft.FontWeight.BOLD,
                                                                color="#FFFFFF",
                                                                max_lines=1,
                                                                overflow=ft.TextOverflow.ELLIPSIS,
                                                            ),
                                                            badge,
                                                        ],
                                                    ),
                                                    ft.Text(
                                                        subtitle_text,
                                                        size=12,
                                                        color="#64748B",
                                                        max_lines=1,
                                                        overflow=ft.TextOverflow.ELLIPSIS,
                                                    ),
                                                ],
                                            ),
                                        ],
                                    ),
                                    ft.IconButton(
                                        icon=ft.Icons.DELETE_OUTLINE,
                                        icon_size=18,
                                        icon_color="#64748B",
                                        width=36,
                                        height=36,
                                        padding=0,
                                        on_click=lambda ev, f=fname, n=data["purpose"]: confirm_delete_purpose(f, n),
                                    ),
                                ],
                            ),
                            ft.Divider(height=1, color="#1E293B"),
                            bottom_section,
                            due_line,
                        ],
                    ),
                )
                cards.controls.append(card)
            cards.controls.append(ft.Container(height=80))

        hub_view, animated_body = build_mobile_view(
            route="/",
            fab=neon_pill_fab("New Purpose", open_new_purpose_dialog),
            controls=[header, ft.Container(height=14), cards, footer_credit()],
        )
        page.views.clear()
        page.views.append(hub_view)
        page.update()
        animate_view_in(animated_body)

    def open_new_purpose_dialog(e):
        sound.play("tap")
        name_field = ft.TextField(label="Purpose (e.g., Food, Rent, Transport)", border_color="#1E3A5F", focused_border_color="#00D4FF")
        budget_field = ft.TextField(label="Monthly Budget (₹)", keyboard_type=ft.KeyboardType.NUMBER, border_color="#1E3A5F", focused_border_color="#00D4FF")
        daily_field = ft.TextField(label="Daily Plan (₹, optional)", value="0", keyboard_type=ft.KeyboardType.NUMBER, border_color="#1E3A5F", focused_border_color="#00D4FF")
        error_text = ft.Text("", color="#FB7185", size=12)

        selected_icon = {"value": "🍛"}
        icon_row = ft.Row(spacing=6, run_spacing=6, wrap=True)

        def refresh_icons():
            icon_row.controls.clear()
            for ic in ICONS:
                active = selected_icon["value"] == ic
                icon_row.controls.append(
                    ft.Container(
                        width=42,
                        height=42,
                        bgcolor="#083344" if active else "#132030",
                        border=ft.Border.all(1.5, "#00D4FF" if active else "#1E293B"),
                        border_radius=12,
                        alignment=ft.Alignment.CENTER,
                        animate=ft.Animation(150, ft.AnimationCurve.EASE_OUT),
                        content=ft.Text(ic, size=18),
                        on_click=lambda ev, chosen=ic: select_icon(chosen),
                    )
                )

        def select_icon(ic):
            sound.play("tap")
            selected_icon["value"] = ic
            refresh_icons()
            page.update()

        refresh_icons()

        def on_mode_change(ev):
            sound.play("tap")
            is_budget = mode_group.value == "budget"
            budget_field.visible = is_budget
            daily_field.visible = is_budget
            page.update()

        mode_group = ft.RadioGroup(
            value="budget",
            on_change=on_mode_change,
            content=ft.Row([
                ft.Radio(value="budget", label="Budget"),
                ft.Radio(value="normal", label="Normal"),
            ]),
        )

        dlg_box = [None]

        async def create_click(ev):
            purpose = (name_field.value or "").strip()
            if not purpose:
                sound.play("error")
                error_text.value = "Please enter a purpose name."
                page.update()
                return

            filename = make_safe_filename(purpose)
            if not filename:
                sound.play("error")
                error_text.value = "Use letters or numbers in the purpose name."
                page.update()
                return
            if load_data(filename) is not None:
                sound.play("error")
                error_text.value = f"'{purpose}' already exists."
                page.update()
                return

            mode = mode_group.value or "budget"

            if mode == "budget":
                try:
                    monthly_budget = parse_amount(budget_field.value, allow_zero=False)
                    daily_plan = parse_amount(daily_field.value or "0", allow_zero=True)
                except ValueError:
                    sound.play("error")
                    error_text.value = "Enter a valid monthly budget (> 0)."
                    page.update()
                    return
            else:
                monthly_budget = 0
                daily_plan = 0

            data = {
                "purpose": purpose,
                "icon": selected_icon["value"],
                "mode": mode,
                "monthly_budget": monthly_budget,
                "daily_plan": daily_plan,
                "expenses": {},
            }
            save_data(filename, data)
            sound.play("create")
            close_dialog(dlg_box[0], play_sound=False)
            await asyncio.sleep(0.05)
            page.run_task(send_device_notification, "New Tracker Created", f"'{purpose}' tracker is ready.")
            show_tracker(filename)

        def cancel_click(ev):
            close_dialog(dlg_box[0])

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor="#0D141F",
            title=ft.Text("New Purpose", weight=ft.FontWeight.BOLD),
            content=ft.Column(
                tight=True,
                spacing=10,
                scroll=ft.ScrollMode.AUTO,
                controls=[name_field, icon_row, mode_group, budget_field, daily_field, error_text],
            ),
            actions=[
                ft.TextButton("Cancel", on_click=cancel_click),
                ft.Button(content="Create", bgcolor="#00D4FF", color="#05070A", on_click=create_click),
            ],
        )
        dlg_box[0] = dialog
        page.show_dialog(dialog)

    # -------- SCREEN 2: MONTHLY & DAILY TRACKER --------
    def show_tracker(filename, year=None, month=None):
        data = load_data(filename)
        if data is None:
            show_hub()
            return

        today = date.today()
        if year is None or month is None:
            year, month = today.year, today.month

        # Tracker renders in its own View stacked above the Hub so Android Back works
        month_heading = date(year, month, 1).strftime("%B %Y")
        month_data = data.get("expenses", {}).get(month_heading, {})
        icon_char = data.get("icon", "🍛")
        breakdown = get_month_breakdown(data, month_heading)

        def open_tracker_settings_dialog(ev):
            sound.play("tap")
            current_budget = _safe_nonneg_int(data.get("monthly_budget"), 0)
            current_daily = _safe_nonneg_int(data.get("daily_plan"), 0)

            budget_field = ft.TextField(
                label="Monthly Budget (₹)",
                value=str(current_budget) if current_budget > 0 else "",
                keyboard_type=ft.KeyboardType.NUMBER,
                visible=data.get("mode") == "budget",
                border_color="#1E3A5F",
                focused_border_color="#00D4FF",
            )
            daily_field = ft.TextField(
                label="Daily Plan (₹, optional)",
                value=str(current_daily),
                keyboard_type=ft.KeyboardType.NUMBER,
                visible=data.get("mode") == "budget",
                border_color="#1E3A5F",
                focused_border_color="#00D4FF",
            )
            status_msg = ft.Text("", color="#34D399", size=12)
            err_text = ft.Text("", color="#FB7185", size=12)

            selected_icon = {"value": data.get("icon", "🍛")}
            icon_row = ft.Row(spacing=6, run_spacing=6, wrap=True)

            def refresh_icons():
                icon_row.controls.clear()
                for ic in ICONS:
                    active = selected_icon["value"] == ic
                    icon_row.controls.append(
                        ft.Container(
                            width=40,
                            height=40,
                            bgcolor="#083344" if active else "#132030",
                            border=ft.Border.all(1.5, "#00D4FF" if active else "#1E293B"),
                            border_radius=12,
                            alignment=ft.Alignment.CENTER,
                            content=ft.Text(ic, size=18),
                            on_click=lambda e2, chosen=ic: select_icon(chosen),
                        )
                    )

            def select_icon(ic):
                sound.play("tap")
                selected_icon["value"] = ic
                refresh_icons()
                page.update()

            refresh_icons()

            def on_mode_change(e2):
                sound.play("tap")
                is_b = mode_group.value == "budget"
                budget_field.visible = is_b
                daily_field.visible = is_b
                err_text.value = ""
                page.update()

            mode_group = ft.RadioGroup(
                value=data.get("mode", "normal"),
                on_change=on_mode_change,
                content=ft.Row([
                    ft.Radio(value="budget", label="Budget"),
                    ft.Radio(value="normal", label="Normal"),
                ]),
            )

            dlg_box = [None]

            async def do_export_csv(e2):
                err_text.value = ""
                status_msg.value = ""
                csv_name = export_month_csv(filename, data, month_heading)
                if not csv_name:
                    sound.play("error")
                    err_text.value = f"No expenses in {month_heading} to export."
                    page.update()
                    return
                sound.play("create")
                close_dialog(dlg_box[0], play_sound=False)
                await asyncio.sleep(0.05)
                page.run_task(send_device_notification, "CSV Exported", f"Saved {csv_name} for {month_heading}.")

            async def save_settings_click(e2):
                mode = mode_group.value or "normal"
                if mode == "budget":
                    try:
                        monthly_budget = parse_amount(budget_field.value, allow_zero=False)
                        daily_plan = parse_amount(daily_field.value or "0", allow_zero=True)
                    except ValueError:
                        sound.play("error")
                        err_text.value = "Enter a valid monthly budget (> 0)."
                        page.update()
                        return
                else:
                    monthly_budget = 0
                    daily_plan = 0

                data["icon"] = selected_icon["value"]
                data["mode"] = mode
                data["monthly_budget"] = monthly_budget
                data["daily_plan"] = daily_plan
                save_data(filename, data)
                sound.play("create")
                close_dialog(dlg_box[0], play_sound=False)
                await asyncio.sleep(0.05)
                show_tracker(filename, year, month)

            def cancel_click(e2):
                close_dialog(dlg_box[0])

            dlg = ft.AlertDialog(
                modal=True,
                bgcolor="#0D141F",
                title=ft.Text(f"Edit {data['purpose']}", weight=ft.FontWeight.BOLD),
                content=ft.Column(
                    tight=True,
                    spacing=10,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        icon_row,
                        mode_group,
                        budget_field,
                        daily_field,
                        ft.Divider(height=1, color="#1E293B"),
                        ft.TextButton(
                            f"Export {month_heading} to CSV",
                            icon=ft.Icons.DOWNLOAD_ROUNDED,
                            on_click=do_export_csv,
                        ),
                        status_msg,
                        err_text,
                    ],
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=cancel_click),
                    ft.Button(content="Save", bgcolor="#00D4FF", color="#05070A", on_click=save_settings_click),
                ],
            )
            dlg_box[0] = dlg
            page.show_dialog(dlg)

        top_bar = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Row(
                    spacing=4,
                    expand=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.IconButton(
                            icon=ft.Icons.ARROW_BACK,
                            icon_color="#E2E8F0",
                            on_click=lambda ev: (sound.play("tap"), show_hub()),
                        ),
                        ft.Text(
                            f"{icon_char} {data['purpose']}",
                            size=19,
                            weight=ft.FontWeight.BOLD,
                            color="#F8FAFC",
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            expand=True,
                            style=ft.TextStyle(
                                letter_spacing=0.6,
                                shadow=[ft.BoxShadow(blur_radius=14, color="#8800E5FF")],
                            ),
                        ),
                    ],
                ),
                ft.Row(
                    spacing=2,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.IconButton(
                            icon=ft.Icons.TUNE_ROUNDED,
                            icon_color="#94A3B8",
                            icon_size=19,
                            width=34,
                            height=34,
                            padding=0,
                            tooltip="Edit Budget & Export CSV",
                            on_click=open_tracker_settings_dialog,
                        ),
                        sound_toggle_button(on_toggled=lambda: show_tracker(filename, year, month)),
                    ],
                ),
            ],
        )

        prev_y, prev_m = shift_month(year, month, -1)
        next_y, next_m = shift_month(year, month, 1)

        month_bar = ft.Container(
            gradient=ft.LinearGradient(colors=["#101D2E", "#0A1019"]),
            border=ft.Border.all(1, "#1E3F63"),
            border_radius=16,
            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
            shadow=ft.BoxShadow(blur_radius=14, color="#1800D4FF"),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Container(
                        width=40,
                        height=36,
                        bgcolor="#132030",
                        border=ft.Border.all(1, "#00D4FF"),
                        border_radius=10,
                        alignment=ft.Alignment.CENTER,
                        ink=True,
                        content=ft.Text("◀", size=14, color="#00D4FF", weight=ft.FontWeight.BOLD),
                        on_click=lambda ev: (sound.play("tap"), show_tracker(filename, prev_y, prev_m)),
                    ),
                    ft.Text(month_heading, size=15, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                    ft.Container(
                        width=40,
                        height=36,
                        bgcolor="#132030",
                        border=ft.Border.all(1, "#00D4FF"),
                        border_radius=10,
                        alignment=ft.Alignment.CENTER,
                        ink=True,
                        content=ft.Text("▶", size=14, color="#00D4FF", weight=ft.FontWeight.BOLD),
                        on_click=lambda ev: (sound.play("tap"), show_tracker(filename, next_y, next_m)),
                    ),
                ],
            ),
        )

        def confirm_delete_expense(dh, idx, item_name, item_amount):
            sound.play("tap")
            dlg_box = [None]

            async def do_delete(ev):
                delete_expense_record(filename, data, month_heading, dh, idx)
                sound.play("delete")
                close_dialog(dlg_box[0], play_sound=False)
                await asyncio.sleep(0.05)
                page.run_task(sync_daily_device_due_reminder)
                show_tracker(filename, year, month)

            def cancel_click(ev):
                close_dialog(dlg_box[0])

            dlg = ft.AlertDialog(
                modal=True,
                bgcolor="#0D141F",
                title=ft.Text("Delete Expense?", weight=ft.FontWeight.BOLD),
                content=ft.Text(
                    f"Remove '{item_name}' (₹{item_amount:,}) from {dh}?",
                    color="#94A3B8",
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=cancel_click),
                    ft.Button(content="Delete", bgcolor="#F43F5E", color="#FFFFFF", on_click=do_delete),
                ],
            )
            dlg_box[0] = dlg
            page.show_dialog(dlg)

        def instant_mark_paid(dh, idx, entry):
            """One-tap permanent verification: Due -> Paid (no confirmation popup, cannot be reversed)."""
            if entry.get("status", "paid") == "paid":
                return
            mark_expense_paid(filename, data, month_heading, dh, idx)
            sound.play("add_paid")
            page.run_task(
                send_device_notification,
                f"{data['purpose']}: Paid",
                f"Verified Paid: {entry['item']} (₹{entry['amount']:,})",
            )
            page.run_task(sync_daily_device_due_reminder)
            show_tracker(filename, year, month)

        total_spent = 0
        total_surplus = 0
        day_cards = []

        sorted_days = sorted(month_data.items(), key=lambda pair: sort_day_key(pair[0]), reverse=True)

        for day_heading, entries in sorted_days:
            day_total = sum(entry["amount"] for entry in entries)
            total_spent += day_total

            status_badge = ft.Container(visible=False)
            if data["mode"] == "budget" and data["daily_plan"] > 0:
                diff = data["daily_plan"] - day_total
                total_surplus += diff
                if diff > 0:
                    status_badge = ft.Container(
                        bgcolor="#06281E",
                        border=ft.Border.all(1, "#10B981"),
                        border_radius=12,
                        padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                        content=ft.Text(f"+₹{diff:,} surplus", size=11, color="#34D399", weight=ft.FontWeight.BOLD),
                    )
                elif diff < 0:
                    status_badge = ft.Container(
                        bgcolor="#3B0816",
                        border=ft.Border.all(1, "#F43F5E"),
                        border_radius=12,
                        padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                        content=ft.Text(f"-₹{abs(diff):,} over", size=11, color="#FB7185", weight=ft.FontWeight.BOLD),
                    )
                else:
                    status_badge = ft.Container(
                        bgcolor="#1E293B",
                        border_radius=12,
                        padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                        content=ft.Text("On plan", size=11, color="#CBD5E1"),
                    )

            entry_rows = []
            for i, entry in enumerate(entries):
                is_due = entry.get("status", "paid") == "due"
                note_text = entry.get("note", "")

                if is_due:
                    pay_control = ft.Container(
                        bgcolor="#2A1B05",
                        border=ft.Border.all(1, "#F59E0B"),
                        border_radius=10,
                        padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                        ink=True,
                        animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
                        tooltip="Tap to mark Paid",
                        on_click=lambda ev, dh=day_heading, idx=i, ent=entry: instant_mark_paid(dh, idx, ent),
                        content=ft.Row(
                            tight=True,
                            spacing=3,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE, size=12, color="#FBBF24"),
                                ft.Text("Pay", size=10.5, weight=ft.FontWeight.BOLD, color="#FBBF24"),
                            ],
                        ),
                    )
                else:
                    pay_control = ft.Container(
                        bgcolor="#06281E",
                        border=ft.Border.all(1, "#10B981"),
                        border_radius=10,
                        padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                        tooltip="Verified Paid",
                        content=ft.Row(
                            tight=True,
                            spacing=3,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.VERIFIED_ROUNDED, size=12, color="#34D399"),
                                ft.Text("Paid", size=10.5, weight=ft.FontWeight.BOLD, color="#34D399"),
                            ],
                        ),
                    )

                item_col = (
                    ft.Column(
                        spacing=2,
                        expand=True,
                        horizontal_alignment=ft.CrossAxisAlignment.START,
                        controls=[
                            ft.Text(
                                entry["item"],
                                size=13.5,
                                color="#E2E8F0",
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                note_text,
                                size=11,
                                color="#7C8FA6",
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    )
                    if note_text
                    else ft.Text(
                        entry["item"],
                        size=13.5,
                        color="#E2E8F0",
                        expand=True,
                        max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    )
                )

                entry_rows.append(
                    ft.Container(
                        bgcolor="#0A111C",
                        border=ft.Border.all(1, "#3D2B0D" if is_due else "#16263A"),
                        border_radius=12,
                        padding=ft.Padding.symmetric(horizontal=11, vertical=8),
                        animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=8,
                            controls=[
                                item_col,
                                ft.Row(
                                    spacing=6,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Text(
                                            f"₹{entry['amount']:,}",
                                            size=13.5,
                                            weight=ft.FontWeight.BOLD,
                                            color="#FBBF24" if is_due else "#38F2FF",
                                            style=ft.TextStyle(
                                                shadow=[
                                                    ft.BoxShadow(
                                                        blur_radius=8,
                                                        color="#44F59E0B" if is_due else "#4400E5FF",
                                                    )
                                                ]
                                            ),
                                        ),
                                        pay_control,
                                        ft.IconButton(
                                            icon=ft.Icons.CLOSE,
                                            icon_size=15,
                                            icon_color="#64748B",
                                            width=28,
                                            height=28,
                                            padding=0,
                                            on_click=lambda ev, dh=day_heading, idx=i, n=entry["item"], a=entry["amount"]: confirm_delete_expense(dh, idx, n, a),
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                )

            day_cards.append(
                ft.Container(
                    gradient=ft.LinearGradient(colors=["#101B2B", "#0A1019"]),
                    border=ft.Border.all(1, "#1D3B5C"),
                    border_radius=18,
                    padding=14,
                    shadow=ft.BoxShadow(blur_radius=16, color="#1600D4FF"),
                    content=ft.Column(
                        spacing=8,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Row(
                                        spacing=8,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        expand=True,
                                        controls=[
                                            ft.Container(
                                                width=3,
                                                height=15,
                                                bgcolor="#00F0FF",
                                                border_radius=4,
                                                shadow=ft.BoxShadow(blur_radius=8, color="#CC00F0FF"),
                                            ),
                                            ft.Text(
                                                day_heading,
                                                size=12,
                                                weight=ft.FontWeight.BOLD,
                                                color="#38F2FF",
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                                expand=True,
                                            ),
                                        ],
                                    ),
                                    status_badge,
                                ],
                            ),
                            *entry_rows,
                            ft.Divider(height=1, color="#1E293B"),
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text("Day Total", size=12, color="#64748B"),
                                    ft.Text(f"₹{day_total:,}", size=13, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                                ],
                            ),
                        ],
                    ),
                )
            )

        paid_due_summary = ft.Row(
            spacing=12,
            wrap=True,
            controls=[
                ft.Text(f"✓ Paid: ₹{breakdown['paid']:,}", size=11.5, color="#34D399", weight=ft.FontWeight.BOLD),
                ft.Text(
                    f"⏳ Due: ₹{breakdown['due']:,}",
                    size=11.5,
                    color="#FBBF24" if breakdown["due"] > 0 else "#64748B",
                    weight=ft.FontWeight.BOLD if breakdown["due"] > 0 else ft.FontWeight.NORMAL,
                ),
            ],
        )

        if data["mode"] == "budget":
            budget = data["monthly_budget"]
            remaining = budget - total_spent
            progress = min(1.0, total_spent / budget) if budget > 0 else 0
            bar_color = "#F43F5E" if progress >= 0.90 else "#00D4FF"

            surplus_pill = ft.Container(visible=False)
            if data["daily_plan"] > 0 and day_cards:
                is_pos = total_surplus >= 0
                surplus_pill = ft.Container(
                    bgcolor="#06281E" if is_pos else "#3B0816",
                    border=ft.Border.all(1, "#10B981" if is_pos else "#F43F5E"),
                    border_radius=12,
                    padding=ft.Padding.symmetric(horizontal=10, vertical=4),
                    content=ft.Text(
                        f"+₹{total_surplus:,} surplus saved" if is_pos else f"-₹{abs(total_surplus):,} over plan",
                        size=11,
                        weight=ft.FontWeight.BOLD,
                        color="#34D399" if is_pos else "#FB7185",
                    ),
                )

            summary_card = ft.Container(
                gradient=ft.LinearGradient(colors=["#0F253A", "#0B121D"]),
                border=ft.Border.all(1, "#00D4FF"),
                border_radius=22,
                padding=18,
                shadow=ft.BoxShadow(blur_radius=22, spread_radius=0, color="#2200D4FF"),
                content=ft.Column(
                    spacing=10,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Column(
                                    spacing=2,
                                    expand=True,
                                    controls=[
                                        ft.Text("Remaining Budget", size=12, color="#94A3B8"),
                                        ft.Text(
                                            f"₹{remaining:,}",
                                            size=27,
                                            weight=ft.FontWeight.BOLD,
                                            color="#FFFFFF" if remaining >= 0 else "#FB7185",
                                            style=ft.TextStyle(
                                                shadow=[
                                                    ft.BoxShadow(
                                                        blur_radius=18,
                                                        color="#6600E5FF" if remaining >= 0 else "#88F43F5E",
                                                    )
                                                ]
                                            ),
                                        ),
                                    ],
                                ),
                                surplus_pill,
                            ],
                        ),
                        ft.ProgressBar(value=progress, color=bar_color, bgcolor="#05070A", height=8, border_radius=8),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            wrap=True,
                            spacing=8,
                            run_spacing=4,
                            controls=[
                                ft.Text(f"Budget: ₹{budget:,}", size=11.5, color="#94A3B8"),
                                ft.Text(f"Spent: ₹{total_spent:,}", size=11.5, color="#E2E8F0", weight=ft.FontWeight.BOLD),
                                ft.Text(f"Plan: ₹{data['daily_plan']}/day", size=11.5, color="#22D3EE")
                                if data["daily_plan"] > 0 else ft.Container(visible=False),
                            ],
                        ),
                        paid_due_summary,
                    ],
                ),
            )
        else:
            summary_card = ft.Container(
                gradient=ft.LinearGradient(colors=["#0F253A", "#0B121D"]),
                border=ft.Border.all(1, "#00D4FF"),
                border_radius=22,
                padding=18,
                shadow=ft.BoxShadow(blur_radius=20, spread_radius=0, color="#2000D4FF"),
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Column(
                            spacing=4,
                            controls=[
                                ft.Text(f"Total Spent ({month_heading})", size=12, color="#94A3B8"),
                                ft.Text(f"₹{total_spent:,}", size=30, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                            ],
                        ),
                        paid_due_summary,
                    ],
                ),
            )

        body = ft.Column(
            spacing=14,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            controls=[
                summary_card,
                *(day_cards if day_cards else [ft.Text(f"No expenses logged for {month_heading}.", color="#64748B")]),
                ft.Container(height=80),
            ],
        )

        def open_add_expense_dialog(ev):
            sound.play("tap")
            default_dt = (
                today
                if (year == today.year and month == today.month)
                else date(year, month, 1)
            )
            date_field = ft.TextField(
                label="Date (DD-MM-YYYY)",
                value=default_dt.strftime("%d-%m-%Y"),
                hint_text="e.g., 15-10-2026",
                border_color="#1E3A5F",
                focused_border_color="#00D4FF",
            )
            item_field = ft.TextField(
                label="Item (e.g., Lunch, Dinner, Auto)",
                border_color="#1E3A5F",
                focused_border_color="#00D4FF",
            )
            amount_field = ft.TextField(
                label="Amount (₹)",
                keyboard_type=ft.KeyboardType.NUMBER,
                border_color="#1E3A5F",
                focused_border_color="#00D4FF",
            )
            note_field = ft.TextField(
                label="Note (optional)",
                hint_text="Add a short note if needed",
                border_color="#1E3A5F",
                focused_border_color="#00D4FF",
            )
            err_text = ft.Text("", color="#FB7185", size=12)

            def set_quick_date(target_dt):
                sound.play("tap")
                date_field.value = target_dt.strftime("%d-%m-%Y")
                page.update()

            dlg_box = [None]

            async def save_click(e2):
                try:
                    chosen_date = datetime.strptime((date_field.value or "").strip(), "%d-%m-%Y").date()
                except ValueError:
                    sound.play("error")
                    err_text.value = "Use DD-MM-YYYY format (e.g., 21-11-2026)."
                    page.update()
                    return

                item = (item_field.value or "").strip()
                if not item:
                    sound.play("error")
                    err_text.value = "Enter an item name."
                    page.update()
                    return
                try:
                    amount = parse_amount(amount_field.value, allow_zero=False)
                except ValueError:
                    sound.play("error")
                    err_text.value = "Enter a valid amount (> 0)."
                    page.update()
                    return

                target_month = chosen_date.strftime("%B %Y")
                prev_spent = get_month_spent(data, target_month)
                add_expense_record(filename, data, item, amount, chosen_date, note=note_field.value or "")
                new_spent = prev_spent + amount

                sound.play("add_due")
                close_dialog(dlg_box[0], play_sound=False)
                await asyncio.sleep(0.05)

                page.run_task(
                    send_device_notification,
                    f"{data['purpose']}: Expense Added",
                    f"Added Due: {item} (₹{amount:,})",
                )
                notify_budget_threshold_crossed(data, target_month, prev_spent, new_spent)
                page.run_task(sync_daily_device_due_reminder)
                show_tracker(filename, chosen_date.year, chosen_date.month)

            def cancel_click(e2):
                close_dialog(dlg_box[0])

            dlg = ft.AlertDialog(
                modal=True,
                bgcolor="#0D141F",
                title=ft.Text(f"Add to {data['purpose']}", weight=ft.FontWeight.BOLD),
                content=ft.Column(
                    tight=True,
                    spacing=10,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        date_field,
                        ft.Row(
                            spacing=6,
                            controls=[
                                ft.TextButton("Today", on_click=lambda e2: set_quick_date(today)),
                                ft.TextButton("Yesterday", on_click=lambda e2: set_quick_date(today - timedelta(days=1))),
                            ],
                        ),
                        item_field,
                        amount_field,
                        note_field,
                        err_text,
                    ],
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=cancel_click),
                    ft.Button(content="Save", bgcolor="#00D4FF", color="#05070A", on_click=save_click),
                ],
            )
            dlg_box[0] = dlg
            page.show_dialog(dlg)

        tracker_view, animated_body = build_mobile_view(
            route=f"/tracker/{filename}",
            fab=neon_pill_fab("Add Expense", open_add_expense_dialog),
            controls=[top_bar, month_bar, ft.Container(height=8), body, footer_credit()],
        )
        if len(page.views) > 1:
            page.views[-1] = tracker_view
        else:
            page.views.append(tracker_view)
        page.update()
        animate_view_in(animated_body)

    def handle_view_pop(e: ft.ViewPopEvent):
        if len(page.views) <= 1:
            return
        sound.play("tap")
        if e.view in page.views:
            page.views.remove(e.view)
        show_hub()

    page.on_view_pop = handle_view_pop
    await show_splash()


ft.run(main, assets_dir="assets")
