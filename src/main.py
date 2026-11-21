import asyncio
import json
import os
import re
from datetime import date, datetime
import flet as ft


# ---------------- BACKEND ----------------

DATA_DIR = os.getenv("FLET_APP_STORAGE_DATA") or "."
os.makedirs(DATA_DIR, exist_ok=True)
ICONS = ["🍛", "🚌", "🏠", "📚", "☕", "🛍️"]


def make_safe_filename(purpose_name):
    slug = re.sub(r"[^a-z0-9]+", "_", purpose_name.strip().lower()).strip("_")
    return f"{slug}.json" if slug else None


def save_data(filename, data):
    """Atomic save: write to a temp file, then replace the real file."""
    path = os.path.join(DATA_DIR, filename)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    os.replace(tmp_path, path)


def load_data(filename):
    path = os.path.join(DATA_DIR, filename)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None

    if isinstance(data, dict):
        if data.get("mode") not in ("budget", "normal"):
            data["mode"] = "normal"
        if not isinstance(data.get("expenses"), dict):
            data["expenses"] = {}
        if not isinstance(data.get("monthly_budget"), (int, float)):
            data["monthly_budget"] = 0
        if not isinstance(data.get("daily_plan"), (int, float)):
            data["daily_plan"] = 0
        if not data.get("icon"):
            data["icon"] = "🍛"
    return data


def parse_amount(text, allow_zero=False):
    """Parse an integer amount; accepts commas, spaces and the ₹ sign."""
    cleaned = (text or "").replace(",", "").replace("₹", "").strip()
    if cleaned == "":
        raise ValueError
    value = int(cleaned)
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError
    return value


def delete_purpose_file(filename):
    path = os.path.join(DATA_DIR, filename)
    if os.path.exists(path):
        os.remove(path)


def list_purposes():
    purposes = []
    for fname in sorted(os.listdir(DATA_DIR)):
        if fname.endswith(".json"):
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


def get_month_spent(data, month_heading=None):
    if month_heading is None:
        month_heading = date.today().strftime("%B %Y")
    month_data = data.get("expenses", {}).get(month_heading, {})
    total = 0
    for entries in month_data.values():
        for entry in entries:
            total += entry.get("amount", 0)
    return total


def add_expense_record(filename, data, item, amount, entry_date):
    month_heading = entry_date.strftime("%B %Y")
    day_heading = entry_date.strftime("%d %b %Y - %A")

    if month_heading not in data["expenses"]:
        data["expenses"][month_heading] = {}

    if day_heading not in data["expenses"][month_heading]:
        data["expenses"][month_heading][day_heading] = []

    data["expenses"][month_heading][day_heading].append({
        "item": item,
        "amount": amount,
    })
    save_data(filename, data)


def delete_expense_record(filename, data, month_heading, day_heading, index):
    month_bucket = data.get("expenses", {}).get(month_heading)
    if not month_bucket or day_heading not in month_bucket:
        return
    entries = month_bucket[day_heading]
    if not (0 <= index < len(entries)):
        return
    entries.pop(index)
    if not entries:
        del month_bucket[day_heading]
    if not month_bucket:
        del data["expenses"][month_heading]
    save_data(filename, data)


def sort_day_key(day_heading):
    try:
        return datetime.strptime(day_heading, "%d %b %Y - %A")
    except ValueError:
        return datetime.min


# ---------------- FRONTEND ----------------

async def main(page: ft.Page):
    page.title = "Expense Tracker"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#05070A"
    page.window.width = 390
    page.window.height = 780
    APP_PADDING = ft.Padding.only(left=28, right=28, top=72, bottom=56)
    page.padding = APP_PADDING
    page.horizontal_alignment = ft.CrossAxisAlignment.STRETCH

    def neon_pill_fab(label, on_click):
        return ft.FloatingActionButton(
            width=152,
            height=48,
            bgcolor="#00D4FF",
            foreground_color="#05070A",
            shape=ft.RoundedRectangleBorder(radius=16),
            on_click=on_click,
            content=ft.Row(
                alignment=ft.MainAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Icon(ft.Icons.ADD, size=18, color="#05070A"),
                    ft.Text(label, size=14, weight=ft.FontWeight.BOLD, color="#05070A"),
                ],
            ),
        )

    def footer_credit():
        return ft.Container(
            padding=ft.Padding.only(top=6, left=2, bottom=2),
            content=ft.Text(
                "Created by Subhadip Ghosh",
                size=11,
                color="#64748B",
                style=ft.TextStyle(letter_spacing=0.6),
            ),
        )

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
            padding=ft.Padding.symmetric(vertical=46, horizontal=20),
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
        )

        page.add(ft.Stack(expand=True, controls=[dark_aura, center_col]))
        page.update()

        # Stage 1 (0.0s - 0.95s): Ghost pops up out of the dark
        await asyncio.sleep(0.08)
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

        page.padding = APP_PADDING
        page.bgcolor = "#05070A"
        show_hub()

    # -------- SCREEN 1: PURPOSE HUB --------
    def show_hub(e=None):
        month_heading = date.today().strftime("%B %Y")

        header = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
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
                ft.Container(
                    gradient=ft.LinearGradient(colors=["#0E2238", "#0A121E"]),
                    border=ft.Border.all(1, "#00D4FF"),
                    border_radius=14,
                    padding=ft.Padding.symmetric(horizontal=11, vertical=6),
                    shadow=ft.BoxShadow(blur_radius=14, color="#3300D4FF"),
                    content=ft.Text(month_heading, size=11, color="#38F2FF", weight=ft.FontWeight.BOLD),
                ),
            ],
        )

        def confirm_delete_purpose(filename, purpose_name):
            def do_delete(ev):
                delete_purpose_file(filename)
                page.pop_dialog()
                show_hub()

            dlg = ft.AlertDialog(
                modal=True,
                bgcolor="#0D141F",
                title=ft.Text("Delete Tracker?", weight=ft.FontWeight.BOLD),
                content=ft.Text(
                    f"Delete '{purpose_name}' and all its saved expenses? This cannot be undone.",
                    color="#94A3B8",
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=lambda ev: page.pop_dialog()),
                    ft.Button(content="Delete", bgcolor="#F43F5E", color="#FFFFFF", on_click=do_delete),
                ],
            )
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
                    content=ft.Text("No trackers yet. Tap + New Purpose below.", color="#64748B"),
                )
            )
        else:
            for fname, data in saved:
                is_budget = data["mode"] == "budget"
                spent = get_month_spent(data, month_heading)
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

                def make_card_hover(ev):
                    hovered = ev.data == "true"
                    ev.control.border = ft.Border.all(1.2, "#00F0FF" if hovered else "#1E3F63")
                    ev.control.shadow = [
                        ft.BoxShadow(blur_radius=24 if hovered else 16, spread_radius=1 if hovered else 0, color="#3300E5FF" if hovered else "#1800D4FF"),
                    ]
                    ev.control.update()

                card = ft.Container(
                    gradient=ft.LinearGradient(colors=["#111D2E", "#0A1019"]),
                    border=ft.Border.all(1, "#1E3F63"),
                    border_radius=20,
                    padding=16,
                    animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
                    shadow=[ft.BoxShadow(blur_radius=16, spread_radius=0, color="#1800D4FF")],
                    on_hover=make_card_hover,
                    on_click=lambda ev, f=fname: show_tracker(f),
                    content=ft.Column(
                        spacing=12,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.START,
                                controls=[
                                    ft.Row(
                                        spacing=14,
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
                                                    ft.Text(subtitle_text, size=12, color="#64748B"),
                                                ],
                                            ),
                                        ],
                                    ),
                                    ft.IconButton(
                                        icon=ft.Icons.DELETE_OUTLINE,
                                        icon_size=18,
                                        icon_color="#64748B",
                                        width=32,
                                        height=32,
                                        padding=0,
                                        on_click=lambda ev, f=fname, n=data["purpose"]: confirm_delete_purpose(f, n),
                                    ),
                                ],
                            ),
                            ft.Divider(height=1, color="#1E293B"),
                            bottom_section,
                        ],
                    ),
                )
                cards.controls.append(card)
            cards.controls.append(ft.Container(height=76))

        hub_view = ft.View(
            route="/",
            bgcolor="#05070A",
            padding=APP_PADDING,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            floating_action_button=neon_pill_fab("New Purpose", open_new_purpose_dialog),
            controls=[header, ft.Container(height=14), cards, footer_credit()],
        )
        page.views.clear()
        page.views.append(hub_view)
        page.update()

    def open_new_purpose_dialog(e):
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
                        width=40,
                        height=40,
                        bgcolor="#083344" if active else "#132030",
                        border=ft.Border.all(1.5, "#00D4FF" if active else "#1E293B"),
                        border_radius=12,
                        alignment=ft.Alignment.CENTER,
                        content=ft.Text(ic, size=18),
                        on_click=lambda ev, chosen=ic: select_icon(chosen),
                    )
                )

        def select_icon(ic):
            selected_icon["value"] = ic
            refresh_icons()
            page.update()

        refresh_icons()

        def on_mode_change(ev):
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

        def create_click(ev):
            purpose = name_field.value.strip()
            if not purpose:
                error_text.value = "Please enter a purpose name."
                page.update()
                return

            filename = make_safe_filename(purpose)
            if not filename:
                error_text.value = "Use letters or numbers in the purpose name."
                page.update()
                return
            if load_data(filename) is not None:
                error_text.value = f"'{purpose}' already exists."
                page.update()
                return

            mode = mode_group.value

            if mode == "budget":
                try:
                    monthly_budget = parse_amount(budget_field.value, allow_zero=False)
                    daily_plan = parse_amount(daily_field.value or "0", allow_zero=True)
                except ValueError:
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
            page.pop_dialog()
            show_tracker(filename)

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
                ft.TextButton("Cancel", on_click=lambda ev: page.pop_dialog()),
                ft.Button(content="Create", bgcolor="#00D4FF", color="#05070A", on_click=create_click),
            ],
        )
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

        top_bar = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Row(
                    spacing=4,
                    expand=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.IconButton(icon=ft.Icons.ARROW_BACK, icon_color="#E2E8F0", on_click=show_hub),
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
                        width=38,
                        height=32,
                        bgcolor="#132030",
                        border=ft.Border.all(1, "#00D4FF"),
                        border_radius=10,
                        alignment=ft.Alignment.CENTER,
                        content=ft.Text("◀", size=14, color="#00D4FF", weight=ft.FontWeight.BOLD),
                        on_click=lambda ev: show_tracker(filename, prev_y, prev_m),
                    ),
                    ft.Text(month_heading, size=15, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                    ft.Container(
                        width=38,
                        height=32,
                        bgcolor="#132030",
                        border=ft.Border.all(1, "#00D4FF"),
                        border_radius=10,
                        alignment=ft.Alignment.CENTER,
                        content=ft.Text("▶", size=14, color="#00D4FF", weight=ft.FontWeight.BOLD),
                        on_click=lambda ev: show_tracker(filename, next_y, next_m),
                    ),
                ],
            ),
        )

        def confirm_delete_expense(dh, idx, item_name, item_amount):
            def do_delete(ev):
                delete_expense_record(filename, data, month_heading, dh, idx)
                page.pop_dialog()
                show_tracker(filename, year, month)

            dlg = ft.AlertDialog(
                modal=True,
                bgcolor="#0D141F",
                title=ft.Text("Delete Expense?", weight=ft.FontWeight.BOLD),
                content=ft.Text(
                    f"Remove '{item_name}' (₹{item_amount:,}) from {dh}?",
                    color="#94A3B8",
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=lambda ev: page.pop_dialog()),
                    ft.Button(content="Delete", bgcolor="#F43F5E", color="#FFFFFF", on_click=do_delete),
                ],
            )
            page.show_dialog(dlg)

        total_spent = 0
        total_surplus = 0
        day_cards = []

        sorted_days = sorted(month_data.items(), key=lambda pair: sort_day_key(pair[0]), reverse=True)

        for day_heading, entries in sorted_days:
            day_total = sum(entry["amount"] for entry in entries)
            total_spent += day_total

            status_badge = ft.Container()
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

            entry_rows = [
                ft.Container(
                    bgcolor="#0A111C",
                    border=ft.Border.all(1, "#16263A"),
                    border_radius=12,
                    padding=ft.Padding.symmetric(horizontal=11, vertical=7),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(entry["item"], size=13.5, color="#E2E8F0", expand=True),
                            ft.Row(
                                spacing=4,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        f"₹{entry['amount']:,}",
                                        size=13.5,
                                        weight=ft.FontWeight.BOLD,
                                        color="#38F2FF",
                                        style=ft.TextStyle(shadow=[ft.BoxShadow(blur_radius=8, color="#4400E5FF")]),
                                    ),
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
                for i, entry in enumerate(entries)
            ]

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

        if data["mode"] == "budget":
            budget = data["monthly_budget"]
            remaining = budget - total_spent
            progress = min(1.0, total_spent / budget) if budget > 0 else 0
            bar_color = "#F43F5E" if progress >= 0.90 else "#00D4FF"

            surplus_pill = ft.Container()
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
                                if data["daily_plan"] > 0 else ft.Container(),
                            ],
                        ),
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
                    spacing=4,
                    controls=[
                        ft.Text(f"Total Spent ({month_heading})", size=12, color="#94A3B8"),
                        ft.Text(f"₹{total_spent:,}", size=30, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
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
                ft.Container(height=76),
            ],
        )

        def open_add_expense_dialog(ev):
            default_date = (
                today.strftime("%d-%m-%Y")
                if (year == today.year and month == today.month)
                else date(year, month, 1).strftime("%d-%m-%Y")
            )
            date_field = ft.TextField(
                label="Date (DD-MM-YYYY)",
                value=default_date,
                hint_text="e.g., 15-10-2026",
                border_color="#1E3A5F",
                focused_border_color="#00D4FF",
            )
            item_field = ft.TextField(label="Item (e.g., Lunch, Dinner, Auto)", border_color="#1E3A5F", focused_border_color="#00D4FF")
            amount_field = ft.TextField(label="Amount (₹)", keyboard_type=ft.KeyboardType.NUMBER, border_color="#1E3A5F", focused_border_color="#00D4FF")
            err_text = ft.Text("", color="#FB7185", size=12)

            def save_click(e2):
                try:
                    chosen_date = datetime.strptime(date_field.value.strip(), "%d-%m-%Y").date()
                except ValueError:
                    err_text.value = "Use DD-MM-YYYY format (e.g., 21-11-2026)."
                    page.update()
                    return

                item = item_field.value.strip()
                if not item:
                    err_text.value = "Enter an item name."
                    page.update()
                    return
                try:
                    amount = parse_amount(amount_field.value, allow_zero=False)
                except ValueError:
                    err_text.value = "Enter a valid amount (> 0)."
                    page.update()
                    return

                add_expense_record(filename, data, item, amount, chosen_date)
                page.pop_dialog()
                show_tracker(filename, chosen_date.year, chosen_date.month)

            dlg = ft.AlertDialog(
                modal=True,
                bgcolor="#0D141F",
                title=ft.Text(f"Add to {data['purpose']}", weight=ft.FontWeight.BOLD),
                content=ft.Column(
                    tight=True,
                    spacing=10,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[date_field, item_field, amount_field, err_text],
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=lambda e2: page.pop_dialog()),
                    ft.Button(content="Save", bgcolor="#00D4FF", color="#05070A", on_click=save_click),
                ],
            )
            page.show_dialog(dlg)

        tracker_view = ft.View(
            route=f"/tracker/{filename}",
            bgcolor="#05070A",
            padding=APP_PADDING,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            floating_action_button=neon_pill_fab("Add Expense", open_add_expense_dialog),
            controls=[top_bar, month_bar, ft.Container(height=4), body, footer_credit()],
        )
        if len(page.views) > 1:
            page.views[-1] = tracker_view
        else:
            page.views.append(tracker_view)
        page.update()

    def handle_view_pop(e: ft.ViewPopEvent):
        if e.view in page.views:
            page.views.remove(e.view)
        show_hub()

    page.on_view_pop = handle_view_pop
    await show_splash()


ft.run(main, assets_dir="assets")
