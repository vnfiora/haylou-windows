#!/usr/bin/env python3
"""
Haylou S40 — Central de Mídia (Windows).
Controle ANC + Multipoint + Game Mode + mídia + volume, com visual premium (Flet).
Conexão Classic Bluetooth RFCOMM (canal 10), protocolo reverso-engenheirado.
Transporte RFCOMM confirmado via HCI snoop 2026-07-08 (ver docs/PROTOCOLO-REAL-S40.md).
"""
import threading
import queue
import socket as _socket
import time
import os
import sys
import flet as ft
import winmedia as wm
import haylou_protocol as proto
import context_engine as ce
import system_integration as sysint
import usage_map as um
import battery_log as blog

import i18n
from i18n import t

# Confirmados via HCI snoop 2026-07-08 (docs/PROTOCOLO-REAL-S40.md)
_AF_BTH          = 32        # Windows: AddressFamily.AF_BTH (Classic BT)
_BTHPROTO_RFCOMM = 3         # Windows: RFCOMM protocol
_CTRL_CHANNEL    = 10        # S40 proprietary control channel (RFCOMM DLCI=0x14)
_ADDR_OUI        = "24:b2:31"  # S40 MAC OUI (confirmed: 24:B2:31:xx:xx:xx)

def _asset(name: str) -> str:
    """Caminho de um asset, funcionando em dev E dentro do .exe (PyInstaller _MEIPASS)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)

# ═══════════════════ DESIGN TOKENS ═══════════════════
class T:
    # ── constantes (NÃO mudam com o tema) ──
    ANC      = "#0065D2"
    TRANSP   = "#137E78"
    NORMAL   = "#64748B"
    R_CARD   = 18
    R_PILL   = 999
    F = "Segoe UI"
    # ── dependentes de tema (preenchidos por apply_palette) ──
    BG = SURFACE = SURFACE2 = BORDER = TXT = TXT_DIM = TXT_FAINT = OK = WARN = ""

# Paletas: dark = original premium quase-preto. light = fundo branco/claro.
# Accent (ANC/TRANSP/NORMAL) é constante; só superfícies/texto/semântico mudam.
PALETTES = {
    "dark":  dict(BG="#08080F", SURFACE="#13131F", SURFACE2="#1B1B2A", BORDER="#26263A",
                  TXT="#FFFFFF", TXT_DIM="#8B8B9E", TXT_FAINT="#5A5A6E",
                  OK="#22D67B", WARN="#FBBF24"),
    "light": dict(BG="#F6F6F8", SURFACE="#FFFFFF", SURFACE2="#EAECF1", BORDER="#DCE1E8",
                  TXT="#0E1116", TXT_DIM="#586072", TXT_FAINT="#616A79",
                  OK="#16A34A", WARN="#D97706"),
}
THEMED_KEYS = ("BG", "SURFACE", "SURFACE2", "BORDER", "TXT", "TXT_DIM", "TXT_FAINT", "OK", "WARN")

def apply_palette(name: str):
    for k, v in PALETTES.get(name, PALETTES["dark"]).items():
        setattr(T, k, v)

apply_palette("dark")  # default no import; main() reaplica conforme o config

# chave i18n por modo (nome e descrição traduzidos na hora do acesso)
# Modo 4 = "ANC+" — observado na captura (S40 tem ANC adaptativo ou nível extra)
_MODE_KEY  = {0: "normal", 1: "anc", 2: "transparency", 4: "anc"}
_MODE_DESC = {0: "normal_desc", 1: "anc_desc", 2: "transp_desc", 4: "anc_desc"}

class _ModeNames:
    """dict-like: MODE_NAMES[m] devolve o nome do modo traduzido no idioma atual."""
    def __getitem__(self, m):
        if m == 4: return "ANC+"
        return t(_MODE_KEY.get(m, "anc"))
    def get(self, m, default=""): return self[m] if m in _MODE_KEY else default
MODE_NAMES = _ModeNames()

def anc_modes():
    """Lista (nome, modo, cor, ícone, descrição) com textos traduzidos."""
    return [
        (t("anc"),          1, T.ANC,    ft.Icons.NOISE_CONTROL_OFF, t("anc_desc")),
        (t("transparency"), 2, T.TRANSP, ft.Icons.HEARING,           t("transp_desc")),
        (t("normal"),       0, T.NORMAL, ft.Icons.MUSIC_NOTE,        t("normal_desc")),
        ("ANC+",            4, T.ANC,    ft.Icons.GRAPHIC_EQ,        t("anc_desc")),
    ]
MODE_COLOR = {1:T.ANC, 2:T.TRANSP, 0:T.NORMAL, 4:T.ANC}
MODE_ICON  = {1:ft.Icons.NOISE_CONTROL_OFF, 2:ft.Icons.HEARING,
              0:ft.Icons.MUSIC_NOTE,        4:ft.Icons.GRAPHIC_EQ}

GET_BATTERY = proto.build_get_battery()

# ═══════════════════ RFCOMM WORKER (Classic BT — Haylou S40) ═══════════════════
from controller import RfcommWorker
if getattr(sys,"frozen",False):
    os.environ["FLET_VIEW_PATH"]=os.path.join(sys._MEIPASS,"flet-client")
def main(page: ft.Page):
    import os
    # define um AppUserModelID proprio ANTES da janela aparecer, pra a barra de
    # tarefas usar o icone do app (s40.ico) em vez do icone generico do Flet.
    sysint.set_app_user_model_id()
    # idioma: usa o salvo no config, senão autodetecta pelo Windows (pt/en)
    i18n.set_lang(sysint.load_config().get("lang"))
    page.title = "Haylou S40"
    page.window.width = 860
    page.window.height = 714  # alto o bastante pra mostrar até o now-playing sem cortar
    page.window.min_width = 790
    page.window.min_height = 600
    page.window.resizable = True   # deixa o usuário esticar se quiser
    page.window.title_bar_hidden = False
    page.window.prevent_close = True  # fechar (X) esconde pro tray em vez de encerrar
    _theme = sysint.load_config().get("modes_theme", "light")  # tema salvo (dark|light)
    apply_palette(_theme)
    page.bgcolor = T.BG
    page.padding = 0
    page.theme = ft.Theme(font_family=T.F, color_scheme_seed="#0065D2")  # rola quando o conteúdo passa da altura da janela
    page.theme_mode = ft.ThemeMode.LIGHT if _theme == "light" else ft.ThemeMode.DARK
    page.fonts = {}
    # ícone da janela/taskbar. s40.ico vai embutido no .exe.
    # page.window.icon não basta no Flet desktop → forçamos via WM_SETICON.
    _ico = _asset("s40.ico")
    try:
        page.window.icon = _ico
    except Exception:
        pass
    sysint.set_window_icon("Haylou S40", _ico)

    state = {"mode": 1, "batt": None, "game": False, "auto": False, "last_auto": None,
             "ctx_app": ""}  # ctx_app = último app REAL em foco (ignora a janela do Haylou)
    tray = {"icon": None}  # ícone da bandeja (atualiza com o modo)

    # lock de interação: quando o user mexe num controle, ignora updates do device
    # por LOCK_MS (evita notify atrasado reverter o que o user acabou de fazer)
    LOCK_MS = 5.0
    touched = {}
    def mark_touch(name): touched[name] = time.time()
    def is_locked(name): return (time.time() - touched.get(name, 0)) < LOCK_MS

    state["mode_locked"] = False  # cadeado: trava o modo (AUTO não mexe)

    # ─── HERO: card grande do modo ativo (com glow + cadeado de override) ───
    # hero sempre tem fundo de cor de modo (accent) → texto branco em ambos os temas.
    # uso "#FEFEFE" (branco-sentinela) pra varredura de tema NÃO trocar pra preto no light.
    hero_icon = ft.Icon(MODE_ICON[1], color="#FEFEFE", size=34)
    hero_name = ft.Text(t("anc"), size=22, weight=ft.FontWeight.W_600, color="#FEFEFE")
    hero_desc = ft.Text(t("anc_desc"), size=12, color="#FEFEFE", opacity=0.7)
    hero_lock = ft.Container(
        content=ft.Icon(ft.Icons.LOCK_OPEN, color="#FEFEFE", size=20),
        ink=True, on_click=lambda e: toggle_lock(), padding=6, border_radius=99,
        tooltip=t("lock_tip"),
        opacity=0.6,
    )
    hero = ft.Container(
        content=ft.Row([
            hero_icon,
            ft.Column([hero_name, hero_desc], spacing=1, tight=True, expand=True),
            hero_lock,
        ], spacing=14, alignment=ft.MainAxisAlignment.START,
           vertical_alignment=ft.CrossAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(vertical=15, horizontal=22),
        border_radius=T.R_CARD,
        bgcolor=T.ANC,
        shadow=ft.BoxShadow(blur_radius=6, spread_radius=-6, color=T.ANC, offset=ft.Offset(0, 8)),
        animate=ft.Animation(280, ft.AnimationCurve.EASE_OUT),
    )

    def set_lock(on):
        """Liga/desliga o cadeado do modo. Travado = a IA (AUTO) não troca o modo."""
        state["mode_locked"] = on
        hero_lock.content.name = ft.Icons.LOCK if on else ft.Icons.LOCK_OPEN
        hero_lock.content.color = T.WARN if on else "#FEFEFE"
        hero_lock.opacity = 1.0 if on else 0.6
        try: page.update()
        except Exception: pass

    def toggle_lock():
        set_lock(not state["mode_locked"])
        set_status(t("mode_locked") if state["mode_locked"] else t("mode_unlocked"),
                   T.WARN if state["mode_locked"] else T.TXT_DIM)

    def paint_hero(modo):
        c = MODE_COLOR[modo]
        hero.bgcolor = c
        hero.shadow = ft.BoxShadow(blur_radius=8, spread_radius=-6, color=c, offset=ft.Offset(0, 8))
        hero_icon.name = MODE_ICON[modo]
        hero_name.value = MODE_NAMES[modo]
        hero_desc.value = next((d for n,m,col,i,d in anc_modes() if m==modo), "")
        sysint.update_tray_mode(tray["icon"], modo,  # reflete modo+bateria no tray
                                get_mode=lambda: state["mode"], get_batt=lambda: state["batt"])
        page.update()

    # ─── chips de modo (compactos, abaixo do hero) ───
    chips = {}
    def make_chip(name, modo, color, icon, desc):
        chip = ft.Container(
            content=ft.Column([
                ft.Icon(icon, color=T.TXT, size=20),
                ft.Text(name, size=11, weight=ft.FontWeight.W_600, color=T.TXT,
                        text_align=ft.TextAlign.CENTER),
            ], spacing=4, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True),
            width=104, height=62, border_radius=14,
            bgcolor=T.SURFACE, border=ft.Border.all(2, T.SURFACE),
            alignment=ft.Alignment(0, 0), ink=True,
            on_click=lambda e, m=modo: on_anc(m),
            animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
            animate_scale=ft.Animation(120, ft.AnimationCurve.EASE_OUT),
        )
        chips[modo] = (chip, color)
        return chip

    def paint_chips(modo):
        for m, (chip, color) in chips.items():
            on = (m == modo)
            chip.border = ft.Border.all(2, color if on else T.SURFACE)
            chip.bgcolor = ft.Colors.with_opacity(0.16, color) if on else T.SURFACE  # tint do accent
        page.update()

    def _persist(key, value):
        """Salva o último estado de um controle no config, pra restaurar ao reabrir
        (o fone, se desconectado no boot, não reporta — então mostramos o que o
        usuário deixou na última vez)."""
        try:
            c = sysint.load_config(); c[key] = value; sysint.save_config(c)
        except Exception: pass

    def on_anc(modo):
        state["mode"] = modo
        mark_touch("anc")
        _persist("last_anc", modo)
        # se a IA (AUTO) está no comando e o user troca na mão, trava o modo —
        # senão a IA reverteria a escolha dele em até 4s. Manual sempre vence.
        auto_override = state["auto"] and not state["mode_locked"]
        if auto_override:
            set_lock(True)
        # feedback de toque: micro-scale
        if modo in chips:
            chips[modo][0].scale = 0.94; page.update()
            threading.Timer(0.12, lambda: (_reset_scale(modo))).start()
        paint_hero(modo); paint_chips(modo)
        set_status(f"{MODE_NAMES[modo]}" + ("  🔒 AUTO pausado" if auto_override else ""), T.WARN)
        worker.send("anc", modo)
        # aprende: escolha manual é o sinal mais forte da preferência (grava local)
        try: um.record(state["ctx_app"], time.localtime().tm_hour, modo)
        except Exception: pass

    def _reset_scale(modo):
        if modo in chips:
            chips[modo][0].scale = 1.0
            try: page.update()
            except Exception: pass

    # ─── bateria + status pill ───
    batt_ring = ft.ProgressRing(width=16, height=16, stroke_width=2, color=T.OK, visible=False)
    batt_text = ft.Text("—", size=13, color=T.WARN, weight=ft.FontWeight.W_700)
    status_dot = ft.Container(width=7, height=7, border_radius=99, bgcolor=T.TXT_FAINT)
    status_lbl = ft.Text(t("starting"), size=11, color=T.TXT_DIM,
                         max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, expand=True)

    # ─── sparkline de bateria (últimas horas, 100% local) ───
    SPARK_BARS = 24  # nº de barras na sparkline
    batt_spark = ft.Row([], spacing=1, alignment=ft.MainAxisAlignment.END,
                        vertical_alignment=ft.CrossAxisAlignment.END, height=14)
    def paint_batt_spark():
        """Redesenha a sparkline a partir do histórico local. Mostra as últimas
        SPARK_BARS leituras (reamostradas); altura da barra = % da bateria."""
        try:
            vals = blog.series()
        except Exception:
            vals = []
        batt_spark.controls.clear()
        if len(vals) < 2:
            batt_spark.visible = False
            return
        # reamostra pra no máximo SPARK_BARS pontos (pega os mais recentes, espaçados)
        if len(vals) > SPARK_BARS:
            step = len(vals) / SPARK_BARS
            vals = [vals[int(i * step)] for i in range(SPARK_BARS)]
        batt_spark.visible = True
        for v in vals:
            h = max(2, round(v / 100 * 12))  # 2..12 px
            col = T.OK if v > 30 else T.ANC
            batt_spark.controls.append(
                ft.Container(width=3, height=h, bgcolor=col, border_radius=1))

    # ─── Game Mode ───
    # TODO (Phase 5): verificar via run-info (ORD_GAME) se o S40 suporta Game Mode.
    # Se o S40 retornar 0xff para ORD_GAME, remover este switch e o handler on_game().
    game_switch = ft.Switch(value=False, active_color=T.OK, on_change=lambda e: on_game(e))
    def on_game(e):
        on = e.control.value
        mark_touch("game")
        _persist("last_game", on)
        set_status(t("game_on") if on else t("game_off"), T.WARN)
        worker.send("game", 1 if on else 0)

    # ─── Multipoint (2 dispositivos simultâneos) — CONFIRMADO S40 ───
    multi_switch = ft.Switch(value=False, active_color=T.OK, on_change=lambda e: on_multi(e))
    def on_multi(e):
        on = e.control.value
        mark_touch("multi")
        _persist("last_multi", on)
        set_status(f"Multipoint {'ON' if on else 'OFF'}", T.WARN)
        worker.send("multi", 1 if on else 0)
    def set_multi_from_device(on):
        if is_locked("multi"): return
        multi_switch.value = on
        try: page.update()
        except Exception: pass

    # ─── Wind Reduction (attr=0x0C) — CONFIRMADO S40 ───
    wind_switch = ft.Switch(value=False, active_color=T.OK, on_change=lambda e: on_wind(e))
    def on_wind(e):
        on = e.control.value
        mark_touch("wind")
        _persist("last_wind", on)
        set_status(f"Redução de vento {'ON' if on else 'OFF'}", T.WARN)
        worker.send("wind", 1 if on else 0)
    def set_wind_from_device(on):
        if is_locked("wind"): return
        wind_switch.value = on
        try: page.update()
        except Exception: pass

    # ─── EQ de HARDWARE (chips por preset) ─────────────────────────────────────
    # Basic Sound: 5 presets via SET_CONFIG (opcode F2, configId=0x0007)
    # Sound Market: 3 presets via opcode 0x12 (payload ASCII EQ paramétrico)
    # Confirmados via captura HCI 2026-07-08
    eq_hw_state = {"sel": "default"}
    eq_hw_chips = {}  # id -> (container, accent_color)

    def make_eq_hw_chip(preset_id, label, is_market=False):
        accent = T.ANC if is_market else T.TRANSP
        c = ft.Container(
            content=ft.Text(label, size=11, weight=ft.FontWeight.W_600, color=T.TXT,
                            text_align=ft.TextAlign.CENTER),
            padding=ft.Padding.symmetric(vertical=6, horizontal=12),
            border_radius=T.R_PILL, bgcolor=T.SURFACE2,
            border=ft.Border.all(1, T.BORDER), ink=True,
            on_click=lambda e, pid=preset_id: on_eq_hw(pid),
            animate=ft.Animation(160, ft.AnimationCurve.EASE_OUT),
        )
        eq_hw_chips[preset_id] = (c, accent)
        return c

    def paint_eq():
        for pid, (c, accent) in eq_hw_chips.items():
            on = (pid == eq_hw_state["sel"])
            c.bgcolor = ft.Colors.with_opacity(0.16, accent) if on else T.SURFACE2
            c.border = ft.Border.all(1, accent if on else T.BORDER)
        try: page.update()
        except Exception: pass

    def on_eq_hw(preset_id):
        eq_hw_state["sel"] = preset_id
        paint_eq()
        _persist("eq_hw", preset_id)
        for pid, label, val in proto.EQ_BASIC_PRESETS:
            if pid == preset_id:
                worker.send("eq_hw", ("basic", val, label))
                return
        for pid, label, payload in proto.EQ_MARKET_PRESETS:
            if pid == preset_id:
                worker.send("eq_hw", ("market", payload, label))
                return

    eq_basic_row = ft.Row(
        [make_eq_hw_chip(pid, label) for pid, label, _ in proto.EQ_BASIC_PRESETS],
        wrap=True, spacing=5, run_spacing=5)
    eq_market_row = ft.Row(
        [make_eq_hw_chip(pid, label, is_market=True) for pid, label, _ in proto.EQ_MARKET_PRESETS],
        wrap=True, spacing=5, run_spacing=5)

    # ─── Perfis de cenário: 1 clique aplica um combo (modo + game + EQ) ───
    # TODO (Phase 5): revisar SCENARIOS após confirmar quais features o S40 suporta.
    # Remover "game" ou "eq" do dict se o S40 não tiver essas features no hardware.
    # Reaproveita on_anc/on_game/on_eq_hw (não duplica lógica).
    SCENARIOS = [
        ("sc_focus", ft.Icons.CENTER_FOCUS_STRONG, dict(anc=1, game=False, eq_hw="soft")),
        ("sc_game",  ft.Icons.SPORTS_ESPORTS,      dict(anc=0, game=True,  eq_hw="default")),
        ("sc_music", ft.Icons.MUSIC_NOTE,          dict(anc=1, game=False, eq_hw="bass")),
        ("sc_call",  ft.Icons.HEADSET_MIC,         dict(anc=2, game=False, eq_hw="default")),
    ]
    def apply_scenario(cfg):
        if cfg.get("anc") is not None:
            on_anc(cfg["anc"])
        if cfg.get("game") is not None:
            mark_touch("game"); game_switch.value = bool(cfg["game"])
            _persist("last_game", bool(cfg["game"]))
            worker.send("game", 1 if cfg["game"] else 0)
        if cfg.get("eq_hw"):
            on_eq_hw(cfg["eq_hw"])
        try: page.update()
        except Exception: pass
    def make_scenario_chip(label_key, icon, cfg):
        return ft.Container(
            content=ft.Row([ft.Icon(icon, size=14, color=T.TXT),
                            ft.Text(t(label_key), size=11, weight=ft.FontWeight.W_600, color=T.TXT)],
                           spacing=5, tight=True),
            padding=ft.Padding.symmetric(vertical=7, horizontal=12),
            border_radius=T.R_PILL, bgcolor=T.SURFACE2, border=ft.Border.all(1, T.BORDER),
            ink=True, on_click=lambda e, c=cfg: apply_scenario(c),
        )
    scenarios_row = ft.Row([make_scenario_chip(l, i, c) for l, i, c in SCENARIOS],
                           wrap=True, spacing=5, run_spacing=5)

    # ─── Now playing (com equalizer animado) ───
    eq_bars = [ft.Container(width=3, height=h, bgcolor=T.OK, border_radius=2,
                            animate=ft.Animation(300, ft.AnimationCurve.EASE_IN_OUT))
               for h in (10, 18, 7, 14)]
    eq_row = ft.Row(eq_bars, spacing=2, alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER)
    np_app = ft.Text("—", size=10, color=T.TXT_FAINT, weight=ft.FontWeight.W_700)
    np_title = ft.Text(t("nothing_playing"), size=13, color=T.TXT, weight=ft.FontWeight.W_600,
                       max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    np_playing = {"v": False}

    def _eq_animator():
        import random
        while True:
            if np_playing["v"]:
                for b in eq_bars:
                    b.height = random.randint(5, 22)
                try: page.update()
                except Exception: pass
            time.sleep(0.32)

    # botão play/pause — container com referência própria, content substituído a cada update
    # (substituir .content por novo ft.Icon é mais confiável que mutar .name em Flet 0.85)
    play_btn = ft.Container(
        content=ft.Icon(ft.Icons.PLAY_ARROW, color=T.TXT, size=30),
        width=48, height=48, border_radius=99, bgcolor=T.SURFACE2,
        alignment=ft.Alignment(0, 0), ink=True,
        animate_scale=ft.Animation(120, ft.AnimationCurve.EASE_OUT),
    )

    def _set_play_icon(playing: bool):
        play_btn.content = ft.Icon(
            ft.Icons.PAUSE if playing else ft.Icons.PLAY_ARROW,
            color=T.TXT, size=30,
        )
        try: play_btn.update()
        except Exception:
            try: page.update()
            except Exception: pass

    def _on_play_pause():
        """Toggle otimista: troca o ícone na hora, confirma pelo SMTC depois."""
        np_playing["v"] = not np_playing["v"]
        _set_play_icon(np_playing["v"])
        wm.play_pause()
        threading.Timer(0.7, refresh_now_playing).start()  # confirma pelo SMTC

    play_btn.on_click = lambda e: _on_play_pause()

    def refresh_now_playing():
        try:
            ss = wm.get_now_playing()
            cur = next((s for s in ss if s["is_current"]), None) or (ss[0] if ss else None)
            if cur and (cur["title"] or cur["artist"]):
                np_app.value = cur["app"].upper()
                txt = cur["title"]
                if cur["artist"]:
                    txt = f"{cur['artist']} — {txt}" if txt else cur["artist"]
                np_title.value = txt or "—"
                np_playing["v"] = cur["playing"]
                for b in eq_bars:
                    b.bgcolor = T.OK if cur["playing"] else T.TXT_FAINT
                    if not cur["playing"]: b.height = 6
            else:
                np_app.value = "—"; np_title.value = t("nothing_playing")
                np_playing["v"] = False
                for b in eq_bars: b.bgcolor = T.TXT_FAINT; b.height = 6
            _set_play_icon(np_playing["v"])
            page.update()
        except Exception: pass

    def media_btn(icon, action, size=24, primary=False):
        return ft.Container(
            content=ft.Icon(icon, color=T.TXT, size=size),
            width=48 if primary else 40, height=48 if primary else 40,
            border_radius=99, bgcolor=T.SURFACE2 if primary else None,
            alignment=ft.Alignment(0, 0), ink=True,
            on_click=lambda e: (action(), _delayed_np()),
            animate_scale=ft.Animation(120, ft.AnimationCurve.EASE_OUT),
        )
    def _delayed_np(): threading.Timer(0.4, refresh_now_playing).start()

    # ─── Volume ───
    vol_value = ft.Text("—", size=12, color=T.TXT, width=40, weight=ft.FontWeight.W_700)
    vol_state = {"dragging": 0.0}  # timestamp do último arrasto (evita re-sync no meio do gesto)
    def apply_volume(v):
        v = max(0, min(100, int(v)))
        vol_state["dragging"] = time.time()
        wm.set_volume(v); vol_slider.value = v; vol_value.value = f"{v}%"; page.update()
    def sync_volume():
        """Relê o volume REAL do endpoint atual e atualiza a tela. Não mexe se o
        usuário arrastou o slider há <2s (pra não brigar com o gesto). Mantém a tela
        fiel quando o endpoint troca por baixo (A2DP <-> Headset, reconexão)."""
        if time.time() - vol_state["dragging"] < 2.0:
            return
        v = wm.get_volume()
        if v is not None and abs(v - (vol_slider.value or 0)) >= 1:
            vol_slider.value = v; vol_value.value = f"{v}%"
            try: page.update()
            except Exception: pass
    _vol_last_send = {"t": 0.0}
    def on_vol_drag(e):
        v = int(e.control.value)
        vol_state["dragging"] = time.time()
        vol_value.value = f"{v}%"
        page.update()
        # throttle: chama set_volume no máximo 25x/s, fora da thread de UI
        now = time.time()
        if now - _vol_last_send["t"] >= 0.04:
            _vol_last_send["t"] = now
            threading.Thread(target=wm.set_volume, args=(v,), daemon=True).start()
    vol_slider = ft.Slider(min=0, max=100, value=50, expand=True, active_color=T.TRANSP,
                           thumb_color=T.TXT, on_change=on_vol_drag,
                           on_change_end=lambda e: apply_volume(e.control.value))
    def vol_step(d):
        cur = wm.get_volume()
        apply_volume((cur if cur is not None else int(vol_slider.value)) + d)

    # ─── AUTO MODE (IA de contexto) ───
    auto_badge = ft.Container(
        content=ft.Row([
            ft.Icon(ft.Icons.AUTO_AWESOME, color=T.TXT_FAINT, size=16),
            ft.Text("AUTO", size=12, weight=ft.FontWeight.W_600, color=T.TXT_FAINT),
        ], spacing=6, tight=True),
        padding=ft.Padding.symmetric(vertical=8, horizontal=14),
        border_radius=T.R_PILL, bgcolor=T.SURFACE,
        border=ft.Border.all(2, T.SURFACE), ink=True,
        on_click=lambda e: toggle_auto(),
        animate=ft.Animation(200, ft.AnimationCurve.EASE_OUT),
        tooltip=t("auto_hint"),
    )
    auto_hint = ft.Text("", size=10, color=T.OK, italic=True,
                        max_lines=2, overflow=ft.TextOverflow.ELLIPSIS, expand=True)

    def paint_auto():
        on = state["auto"]
        auto_badge.bgcolor = ft.Colors.with_opacity(0.13, T.OK) if on else T.SURFACE
        auto_badge.border = ft.Border.all(2, T.OK if on else T.SURFACE)
        auto_badge.content.controls[0].color = T.OK if on else T.TXT_FAINT
        auto_badge.content.controls[1].color = T.OK if on else T.TXT_FAINT
        auto_hint.value = "" if on else ""
        page.update()

    def toggle_auto():
        state["auto"] = not state["auto"]
        paint_auto()
        if state["auto"]:
            if state["mode_locked"]:
                set_lock(False)  # ligar a IA destrava o modo (o user quer ela no comando)
            set_status(t("auto_on"), T.OK)
            threading.Thread(target=lambda: _auto_tick(force=True), daemon=True).start()
        else:
            set_status(t("auto_off"), T.TXT_DIM)

    def _auto_tick(force=False):
        """aplica o modo sugerido pelo contexto (se AUTO ligado e o modo não estiver travado)"""
        if not state["auto"] or state["mode_locked"]:
            return
        try:
            modo, game, motivo = ce.suggest_mode()
            # overlay do mapa de uso local: se você tem um hábito claro nesse
            # app + período, a SUA preferência vence a heurística genérica
            learned = um.predict(state["ctx_app"], time.localtime().tm_hour)
            if learned:
                lmode, share, _total = learned
                modo = lmode
                motivo = t("auto_habit", mode=MODE_NAMES[lmode], pct=int(share*100))
            if modo is not None and (force or modo != state["last_auto"]):
                state["last_auto"] = modo
                state["mode"] = modo
                paint_hero(modo); paint_chips(modo)
                # hint curto (não corta): só "AUTO → Modo". O motivo completo vai no status.
                auto_hint.value = t("auto_applied", mode=MODE_NAMES[modo])
                set_status(f"AUTO: {MODE_NAMES[modo]} · {motivo}", T.OK)
                worker.send("anc", modo)
                if game and not state["game"]:
                    game_switch.value = True; state["game"] = True
                    worker.send("game", 1); page.update()
        except Exception:
            pass

    def _auto_loop():
        while True:
            time.sleep(4)
            if state["auto"]:
                _auto_tick()

    # rastreia o último app REAL em foco (ignora a janela do próprio Haylou) pra o
    # aprendizado saber em que app você estava quando trocou de modo
    SELF_PROCS = ("haylou", "python", "pythonw", "flet", "applicationframehost")
    def _ctx_sampler():
        while True:
            try:
                p = ce.get_foreground_process()
                if p and not any(s in p for s in SELF_PROCS):
                    state["ctx_app"] = p
            except Exception:
                pass
            time.sleep(2)

    # ─── callbacks thread-safe ───
    def set_status(text, color=T.TXT_DIM):
        status_lbl.value = text; status_lbl.color = color; status_dot.bgcolor = color
        try: page.update()
        except Exception: pass
    def set_batt(pct):
        state["batt"] = pct
        batt_text.value = f"{pct}%"
        batt_text.color = T.OK if pct > 30 else T.ANC
        try: blog.record(pct); paint_batt_spark()  # histórico + sparkline
        except Exception: pass
        try: page.update()
        except Exception: pass
        # atualiza o tooltip do tray com a bateria nova
        try: sysint.update_tray_mode(tray["icon"], state["mode"],
                                     get_mode=lambda: state["mode"], get_batt=lambda: state["batt"])
        except Exception: pass
    def set_mode_from_device(modo):
        if is_locked("anc"): return  # user acabou de trocar — não sobrescreve
        state["mode"] = modo
        paint_hero(modo); paint_chips(modo)
    def set_game_from_device(on):
        if is_locked("game"): return  # user mexeu agora — não sobrescreve
        state["game"] = on; game_switch.value = on
        try: page.update()
        except Exception: pass
    # ─── LAYOUT ───
    img_path = os.path.join(os.path.dirname(__file__), "assets", "s40.png")

    def section(title, *content):
        return ft.Container(
            content=ft.Column([
                ft.Text(title.upper(), size=10, color=T.TXT_FAINT, weight=ft.FontWeight.W_700),
                *content,
            ], spacing=8),
            padding=12, border_radius=T.R_CARD, bgcolor=T.SURFACE,
        )

    # ─── Onboarding banner (1ª vez) ───
    cfg0 = sysint.load_config()
    onboard_banner = ft.Container(
        visible=not cfg0.get("onboarded", False),
        content=ft.Row([
            ft.Icon(ft.Icons.TIPS_AND_UPDATES, color=T.WARN, size=18),
            ft.Text(t("onboard"), size=11, color=T.TXT_DIM, expand=True),
            ft.Container(content=ft.Icon(ft.Icons.CLOSE, color=T.TXT_FAINT, size=16),
                         ink=True, on_click=lambda e: dismiss_onboard(), padding=4, border_radius=99),
        ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(vertical=10, horizontal=14),
        border_radius=12, bgcolor=ft.Colors.with_opacity(0.10, T.WARN),
        border=ft.Border.all(1, ft.Colors.with_opacity(0.28, T.WARN)),
    )
    def dismiss_onboard():
        onboard_banner.visible = False
        c = sysint.load_config(); c["onboarded"] = True; sysint.save_config(c)
        page.update()

    # ─── botão settings (auto-start) ───
    autostart_on = {"v": sysint.is_autostart_enabled()}
    def toggle_autostart(e):
        autostart_on["v"] = not autostart_on["v"]
        ok = sysint.set_autostart(autostart_on["v"])
        settings_btn.icon_color = T.OK if (autostart_on["v"] and ok) else T.TXT_FAINT
        set_status(t("autostart_set", on="ON" if autostart_on["v"] else "OFF"), T.OK)
        page.update()
    settings_btn = ft.IconButton(ft.Icons.ROCKET_LAUNCH, icon_size=18,
                                 icon_color=T.OK if autostart_on["v"] else T.TXT_FAINT,
                                 tooltip=t("autostart_tip"), on_click=toggle_autostart)

    # ─── TEMA dark ⇄ light (toggle instantâneo) ───
    # Recolor por varredura: troca SÓ as cores do tema na árvore já montada — não
    # relança o app, não rebuilda a UI. Cores de accent (ANC/TRANSP) ficam intactas.
    def _iter_controls(items):
        for c in items:
            if not isinstance(c, ft.Control):
                continue
            yield c
            ct = getattr(c, "content", None)
            if isinstance(ct, ft.Control):
                yield from _iter_controls([ct])
            sub = getattr(c, "controls", None)
            if isinstance(sub, (list, tuple)):
                yield from _iter_controls(sub)

    _COLOR_ATTRS = ("color", "bgcolor", "icon_color", "active_color",
                    "thumb_color", "active_track_color")

    def _reborder(b, trans):
        """Recria o ft.Border com as cores remapeadas (objeto NOVO — mutar in-place
        não dispara re-render no Flet). Retorna None se não for um Border."""
        if not isinstance(b, ft.Border):
            return None
        def _side(s):
            col = getattr(s, "color", None) if s is not None else None
            if isinstance(col, str) and col.upper() in trans:
                return ft.BorderSide(getattr(s, "width", 1) or 1, trans[col.upper()])
            return s
        return ft.Border(left=_side(b.left), top=_side(b.top),
                         right=_side(b.right), bottom=_side(b.bottom))

    def set_theme(name):
        old = {k: getattr(T, k) for k in THEMED_KEYS}
        apply_palette(name)
        trans = {old[k].upper(): getattr(T, k) for k in THEMED_KEYS}
        for c in _iter_controls(page.controls):
            try:  # um controle problemático não pode abortar a varredura toda
                for a in _COLOR_ATTRS:
                    v = getattr(c, a, None)
                    if isinstance(v, str) and v.upper() in trans:
                        setattr(c, a, trans[v.upper()])
                nb = _reborder(getattr(c, "border", None), trans)
                if nb is not None:
                    c.border = nb  # reatribui objeto novo → Flet re-renderiza a borda
            except Exception:
                pass
        # re-aplica estados dinâmicos (bordas/tints de seleção) com a paleta nova
        try:
            paint_chips(state["mode"]); paint_eq(); paint_auto()
        except Exception:
            pass
        page.bgcolor = T.BG
        page.theme_mode = ft.ThemeMode.LIGHT if name == "light" else ft.ThemeMode.DARK
        cfg_t = sysint.load_config(); cfg_t["modes_theme"] = name; sysint.save_config(cfg_t)
        is_dark = (name != "light")
        theme_btn.icon = ft.Icons.LIGHT_MODE if is_dark else ft.Icons.DARK_MODE
        theme_btn.tooltip = t("theme_light") if is_dark else t("theme_dark")
        set_status(t("theme_light_set") if not is_dark else t("theme_dark_set"), T.TXT_DIM)
        page.update()

    def toggle_theme(e):
        cur = sysint.load_config().get("modes_theme", "light")
        set_theme("light" if cur == "dark" else "dark")
    theme_btn = ft.IconButton(
        ft.Icons.LIGHT_MODE if _theme != "light" else ft.Icons.DARK_MODE,
        icon_size=18, icon_color=T.TXT_DIM,
        tooltip=t("theme_light") if _theme != "light" else t("theme_dark"),
        on_click=toggle_theme)

    # ─── botão de idioma (PT ⇄ EN) ───
    # Salva o novo idioma e REINICIA o processo limpo (re-exec do mesmo .exe). Recriar a
    # UI no mesmo processo duplicaria worker BLE / hotkeys / threads — re-exec é o jeito
    # seguro de reaplicar a tradução sem deixar lixo rodando.
    def toggle_lang(e=None):
        new = "en" if i18n.get_lang() == "pt" else "pt"
        c = sysint.load_config(); c["lang"] = new; sysint.save_config(c)
        i18n.set_lang(new)  # aplica já pros próximos textos/notificações
        title = "Idioma alterado" if new == "pt" else "Language changed"
        body = ("Feche e abra o app de novo pra aplicar o novo idioma."
                if new == "pt" else "Close and reopen the app to apply the new language.")
        # diálogo (não o status pequeno, que cortava o texto)
        dlg = ft.AlertDialog(
            modal=True, title=ft.Text(title),
            content=ft.Text(body, size=13, width=320),
            actions=[ft.TextButton("OK", on_click=lambda ev: _close_dialog(dlg))],
        )
        _show_dialog(dlg)
        try: sysint.notify("Haylou S40", body)
        except Exception: pass
    lang_btn = ft.IconButton(ft.Icons.TRANSLATE, icon_size=18, icon_color=T.TXT_DIM,
                             tooltip=t("lang_tip"), on_click=toggle_lang)

    # ─── botão reconectar (força nova conexão RFCOMM na hora) ───
    def do_reconnect(e=None):
        set_status(t("reconnecting"), T.WARN)
        worker.send("force_reconnect")
    reconnect_btn = ft.IconButton(ft.Icons.REFRESH, icon_size=18, icon_color=T.TXT_DIM,
                                  tooltip=t("reconnect_tip"), on_click=do_reconnect)

    # ─── helpers de dialog (Flet 0.85: overlay + open flag) ───
    def _show_dialog(dlg):
        if dlg not in page.overlay:
            page.overlay.append(dlg)
        dlg.open = True; page.update()
    def _close_dialog(dlg):
        dlg.open = False; page.update()

    # ─── ESTATÍSTICAS de uso (do aprendizado local) ───
    def open_stats(e=None):
        try: s = um.summary()
        except Exception: s = {"total": 0, "by_mode": {}, "top_apps": []}
        rows = []
        if s["total"] == 0:
            rows.append(ft.Text(t("stats_empty"), size=12, color=T.TXT_DIM))
        else:
            rows.append(ft.Text(t("stats_total", n=s["total"]), size=11, color=T.TXT_FAINT))
            for nome, n in s["by_mode"].items():
                pct = round(n / s["total"] * 100) if s["total"] else 0
                rows.append(ft.Row([
                    ft.Text(nome, size=12, color=T.TXT, width=110),
                    ft.Container(height=8, width=max(4, pct * 1.6), bgcolor=T.TRANSP, border_radius=4),
                    ft.Text(f"{pct}%", size=11, color=T.TXT_DIM),
                ], spacing=8))
            if s["top_apps"]:
                rows.append(ft.Text(t("stats_top_apps"), size=11,
                                    color=T.TXT_FAINT, weight=ft.FontWeight.W_700))
                for app, pref, n in s["top_apps"]:
                    rows.append(ft.Text(f"• {app} → {um.MODE_LABELS.get(pref,'?')} ({n}x)",
                                        size=12, color=T.TXT))
        dlg = ft.AlertDialog(
            modal=True, title=ft.Text(t("stats_title")),
            content=ft.Column(rows, tight=True, spacing=8, width=360, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton(t("close"), on_click=lambda ev: _close_dialog(dlg))],
        )
        _show_dialog(dlg)
    stats_btn = ft.IconButton(ft.Icons.INSIGHTS, icon_size=18, icon_color=T.TXT_DIM,
                              tooltip=t("stats_tip"), on_click=open_stats)

    def tr(pt,en): return pt if i18n.get_lang()=='pt' else en
    blue='#0065D2'
    def label(title,size=14):
        return ft.Text(title,size=size,color=T.TXT,weight=ft.FontWeight.W_600)
    def tile(icon,color):
        return ft.Container(content=ft.Icon(icon,color='#FEFEFE',size=19),width=32,height=32,
                            alignment=ft.Alignment(0,0),border_radius=10,bgcolor=color)
    def line(icon,color,title,note,action):
        return ft.Row([tile(icon,color),ft.Column([label(title),note if isinstance(note,ft.Text)
            else ft.Text(note,size=12,color=T.TXT_DIM)],spacing=2,expand=True),action],spacing=13)
    def card(*items):
        rows=[]
        for item in items:
            if rows: rows.append(ft.Divider(height=1,color=T.BORDER))
            rows.append(item)
        return ft.Container(content=ft.Column(rows,spacing=12),bgcolor=T.SURFACE,
            padding=17,border_radius=16,border=ft.Border.all(1,T.BORDER))
    def pref(key):
        return ft.Switch(value=cfg0.get(key,True),active_color=blue,
                         on_change=lambda e:_persist(key,e.control.value))
    I=ft.Icons
    pending=tr('Aguardando o fone','Waiting for headphones')
    notes={k:ft.Text(pending,color=T.TXT_DIM,size=12) for k in ('game','multi')}
    def report(key,on,confirmed):
        ctl=game_switch if key=='game' else multi_switch
        ctl.value=on
        if key=='game': state['game']=on
        notes[key].value=((tr('Comando aceito','Command accepted') if key=='multi' else tr('Confirmado pelo fone','Confirmed by headphones')) if confirmed else
                          tr('Comando enviado','Command sent')) + (' · ON' if on else ' · OFF')
        page.update()
    connection=ft.Text(pending,size=13,color=T.TXT_DIM)
    def connection_changed(code):
        text={'idle':pending,'link':tr('Conectando…','Connecting…'),
              'ready':tr('Conectado','Connected'),'retry':tr('Tentando reconectar…','Retrying…')}[code]
        if state.get("link")==code: return
        state["link"]=code
        connection.value=text
        connection.color=T.OK if code=='ready' else T.TXT_DIM
        for ctl in (game_switch,multi_switch,wind_switch,noise,eq_panel,scenarios_row):
            ctl.disabled=code!='ready'
        if code!='ready':
            for n in notes.values(): n.value=text
            batt_text.value='—'
            state['batt']=None
        set_status(text,connection.color)
    noise=ft.Column([hero,ft.Row([make_chip(n,m,c,i,d) for n,m,c,i,d in anc_modes()],
            alignment=ft.MainAxisAlignment.SPACE_EVENLY)],spacing=12)
    eq_panel=ft.Column([
            section("EQUALIZADOR",
                ft.Column([
                    ft.Row([
                        ft.Icon(ft.Icons.GRAPHIC_EQ, color=T.TRANSP, size=16),
                        ft.Text("Basic Sound", size=13, color=T.TXT, weight=ft.FontWeight.W_600),
                    ], spacing=8),
                    ft.Text("5 presets de hardware integrados", size=10, color=T.TXT_FAINT),
                    eq_basic_row,
                ], spacing=6, tight=True),
                ft.Divider(height=1, color=T.BORDER),
                ft.Column([
                    ft.Row([
                        ft.Icon(ft.Icons.TUNE, color=T.ANC, size=16),
                        ft.Text("Sound Market", size=13, color=T.TXT, weight=ft.FontWeight.W_600),
                    ], spacing=8),
                    ft.Text("EQ paramétrico avançado", size=10, color=T.TXT_FAINT),
                    eq_market_row,
                ], spacing=6, tight=True),
                ft.Container(
                    content=ft.Row([
                        ft.Icon(ft.Icons.SURROUND_SOUND, color=T.TRANSP, size=18),
                        ft.Text(t("spatial"), size=12, color=T.TRANSP, weight=ft.FontWeight.W_600),
                    ], spacing=8, alignment=ft.MainAxisAlignment.CENTER),
                    on_click=lambda e: wm.toggle_spatial_panel(), ink=True,
                    padding=ft.Padding.symmetric(vertical=8, horizontal=0), border_radius=10,
                    tooltip=t("spatial_tip"),
                ),
            ),
    ])
    pages=[
        ft.Column([onboard_banner,noise,card(
            line(I.SPORTS_ESPORTS,'#7054D9',tr('Gamer · Baixa latência','Game · Low latency'),notes['game'],game_switch),
            line(I.DEVICE_HUB,blue,tr('Multidispositivo','Multipoint'),notes['multi'],multi_switch),
            line(I.AIR,'#198479',tr('Redução de vento','Wind reduction'),tr('Microfone','Microphone'),wind_switch)),
            scenarios_row],spacing=18),
        ft.Column([eq_panel,
            ft.Container(
                content=ft.Column([
                    ft.Row([
                        ft.Container(content=eq_row, width=26, height=26, alignment=ft.Alignment(0, 0)),
                        ft.Column([np_app, np_title], spacing=1, expand=True, tight=True),
                    ], spacing=10),
                    ft.Row([
                        media_btn(ft.Icons.SKIP_PREVIOUS, wm.prev_track),
                        play_btn,
                        media_btn(ft.Icons.SKIP_NEXT, wm.next_track),
                    ], alignment=ft.MainAxisAlignment.CENTER, spacing=14),
                    ft.Row([
                        ft.Container(content=ft.Icon(ft.Icons.REMOVE, color=T.TXT_DIM, size=18),
                                     width=30, height=30, border_radius=99, ink=True,
                                     alignment=ft.Alignment(0, 0), on_click=lambda e: vol_step(-5)),
                        vol_slider,
                        ft.Container(content=ft.Icon(ft.Icons.ADD, color=T.TXT_DIM, size=18),
                                     width=30, height=30, border_radius=99, ink=True,
                                     alignment=ft.Alignment(0, 0), on_click=lambda e: vol_step(5)),
                        vol_value,
                    ], spacing=2),
                ], spacing=8),
                padding=12, border_radius=T.R_CARD, bgcolor=T.SURFACE,
            ),

        ],spacing=16),
        ft.Column([label(tr('Ao conectar o S40','When S40 connects'),18),
            card(line(I.OPEN_IN_NEW,blue,tr('Abrir o aplicativo','Open the app'),tr('Mostrar uma vez por conexão','Show once per connection'),pref('open_on_connect')),
                 line(I.SPORTS_ESPORTS,'#7054D9',tr('Ativar modo Gamer','Enable game mode'),tr('Reduzir o atraso do áudio','Reduce audio latency'),pref('auto_game')),
                 line(I.DEVICE_HUB,'#198479',tr('Ativar multidispositivo','Enable multipoint'),tr('Usar dois dispositivos ao mesmo tempo','Use two devices at once'),pref('auto_multi'))),
            label(tr('Controle de ruído por contexto','Adaptive noise control'),16),
            card(ft.Row([auto_badge,auto_hint]))],spacing=16),
        ft.Column([card(line(I.ROCKET_LAUNCH,blue,tr('Iniciar com o Windows','Start with Windows'),
                        tr('Monitorar na bandeja do sistema','Monitor in system tray'),settings_btn),
                    line(I.LANGUAGE,'#198479',tr('Idioma','Language'),tr('Português','English'),lang_btn),
                    line(I.DARK_MODE,'#7054D9',tr('Aparência','Appearance'),tr('Claro ou escuro','Light or dark'),theme_btn),
                    line(I.INSIGHTS,'#D97706',tr('Estatísticas','Statistics'),tr('Histórico de uso','Usage history'),stats_btn)),
                    ft.Text(tr('Fechar a janela mantém a detecção ativa. Sair encerra o monitoramento.',
                               'Closing the window keeps detection active. Quit stops monitoring.'),color=T.TXT_DIM,size=13)],spacing=15)]
    titles=[tr('Visão geral','Overview'),tr('Som e mídia','Sound & media'),tr('Automações','Automation'),tr('Ajustes','Settings')]
    heading=label(titles[0],27)
    nav=[]
    def select(i):
        heading.value=titles[i]
        for j,item in enumerate(nav):
            item.bgcolor=T.SURFACE if j==i else None
            pages[j].visible=j==i
        page.update()
    for i,(icon,color) in enumerate(zip([I.HEADPHONES,I.GRAPHIC_EQ,I.BOLT,I.SETTINGS],
                                         [blue,'#7054D9','#E48619','#69768C'])):
        pages[i].visible=i==0
        nav.append(ft.Container(content=ft.Row([tile(icon,color),label(titles[i],13)]),
                    padding=9,border_radius=13,ink=True,bgcolor=T.SURFACE if not i else None,
                    on_click=(lambda j:lambda e:select(j))(i)))
    sidebar=ft.Container(width=214,bgcolor=T.SURFACE2,padding=15,content=ft.Column([
        ft.Container(content=ft.Column([ft.Image(src=img_path,width=112,height=104,fit=ft.BoxFit.CONTAIN),
            label('Haylou S40',20),connection],horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=4),alignment=ft.Alignment(0,0),padding=15),
        *nav,ft.Container(expand=True),ft.Row([status_dot,status_lbl],spacing=6),
        ft.TextButton(tr('Sair','Quit'),icon=I.POWER_SETTINGS_NEW,on_click=lambda e:quit_app())
    ],spacing=6))
    root=ft.Row([sidebar,ft.Container(expand=True,padding=25,content=ft.Column([
        ft.Row([heading,ft.Container(expand=True),batt_spark,ft.Icon(I.BATTERY_FULL,size=18,color=T.OK),batt_text,reconnect_btn]),
        ft.Column(pages,expand=True,scroll=ft.ScrollMode.AUTO,spacing=0)
    ],spacing=20))],spacing=0,expand=True,vertical_alignment=ft.CrossAxisAlignment.STRETCH)
    connection_changed('idle')
    page.add(root)
    page.update()
    # restaura o ÚLTIMO estado salvo (modo/game/leak/multi) — só visual.
    _last_anc = cfg0.get("last_anc", 1)
    state["mode"] = _last_anc if _last_anc in (0, 1, 2, 4) else 1
    game_switch.value = bool(cfg0.get("last_game", False))
    multi_switch.value = bool(cfg0.get("last_multi", False))
    wind_switch.value = bool(cfg0.get("last_wind", False))
    paint_hero(state["mode"]); paint_chips(state["mode"])


    # volume inicial
    try:
        v = wm.get_volume()
        if v is not None: vol_slider.value = v; vol_value.value = f"{v}%"; page.update()
    except Exception: pass

    # now playing + equalizer + poller
    refresh_now_playing()
    threading.Thread(target=_eq_animator, daemon=True).start()
    def _np_poller():
        while True:
            time.sleep(5); refresh_now_playing(); sync_volume()
    threading.Thread(target=_np_poller, daemon=True).start()

    # loop da IA de contexto (AUTO) + rastreador de app em foco (alimenta o aprendizado)
    paint_auto()
    threading.Thread(target=_auto_loop, daemon=True).start()
    threading.Thread(target=_ctx_sampler, daemon=True).start()

    # ─── PERSISTÊNCIA: restaura último EQ de hardware salvo ───
    cfg = sysint.load_config()
    _saved_eq = cfg.get("eq_hw", "default")
    _valid_eq_ids = {pid for pid, _, _ in proto.EQ_BASIC_PRESETS} | \
                    {pid for pid, _, _ in proto.EQ_MARKET_PRESETS}
    if _saved_eq in _valid_eq_ids:
        eq_hw_state["sel"] = _saved_eq
        paint_eq()

    # RFCOMM worker — endereço vem do config; descobre via WinRT na 1ª conexão
    def _save_device(addr, name):
        c = sysint.load_config(); c["device_addr"] = addr
        if name: c["device_name"] = name
        sysint.save_config(c)
    global worker
    worker = RfcommWorker(connection_changed, set_batt, set_mode_from_device,
                          set_game_from_device,
                          on_multi=set_multi_from_device,
                          on_wind=set_wind_from_device,
                          addr=cfg.get("device_addr"), on_device=_save_device, arrival=lambda:show_window(),report=report)

    # ─── NOTIFICAÇÃO de bateria baixa: avisa 1x ao cruzar 20% (baixa) e 1x ao cruzar
    #     10% (crítica). Rearma quando recarrega acima de 30%. ───
    batt_warned = {"low": False, "crit": False}
    _orig_set_batt = set_batt
    def set_batt(pct):
        _orig_set_batt(pct)
        if pct <= 10 and not batt_warned["crit"]:
            batt_warned["crit"] = True; batt_warned["low"] = True
            sysint.notify("Haylou S40", t("batt_crit", pct=pct))
        elif pct <= 20 and not batt_warned["low"]:
            batt_warned["low"] = True
            sysint.notify("Haylou S40", t("batt_low", pct=pct))
        elif pct > 30:
            batt_warned["low"] = False; batt_warned["crit"] = False
    worker.on_batt = set_batt  # reaponta pro wrapper

    # ─── HOTKEYS GLOBAIS ───
    # Ctrl+Alt+A cicla ANC→Transparência→Normal. Atalhos diretos pra cada modo e Game,
    # pra trocar de qualquer lugar sem ciclar. Falha de uma não impede as outras.
    def cycle_anc():
        nxt = {1: 2, 2: 0, 0: 1}.get(state["mode"], 1)
        on_anc(nxt)
    def toggle_game_hotkey():
        new = not game_switch.value
        game_switch.value = new
        on_game(type("E", (), {"control": game_switch})())  # reusa o handler real
    sysint.register_hotkey("ctrl+alt+a", cycle_anc)
    sysint.register_hotkey("ctrl+alt+shift+1", lambda: on_anc(1))  # ANC
    sysint.register_hotkey("ctrl+alt+shift+2", lambda: on_anc(2))  # Transparência
    sysint.register_hotkey("ctrl+alt+shift+0", lambda: on_anc(0))  # Normal
    sysint.register_hotkey("ctrl+alt+g", toggle_game_hotkey)  # Game on/off

    # ─── SYSTEM TRAY: menu rápido (clicar abre, ações trocam modo) ───
    def show_window():
        # chamado de uma thread do pystray → faz só set de propriedades + update
        # (to_front é async no Flet 0.85; não chamamos daqui). Reaplica algumas vezes
        # porque o backend pode demorar a processar o 'visible'.
        def _do():
            for _ in range(3):
                try:
                    page.window.skip_task_bar = False
                    page.window.visible = True
                    page.window.minimized = False
                    page.update()
                except Exception: pass
                time.sleep(0.15)
            # traz pra frente via WinAPI (não depende do método async do Flet)
            try: sysint.focus_existing_window("Haylou S40")
            except Exception: pass
        threading.Thread(target=_do, daemon=True).start()
    def quit_app():
        import os as _os; _os._exit(0)

    # ─── fechar (X) esconde pro tray em vez de encerrar (sair = menu do tray) ───
    # Na 1ª vez avisa que continua no tray (senão parece que travou). Depois fica quieto.
    def hide_window():
        # esconde da barra de tarefas mas mantém a janela viva (mais fácil de
        # trazer de volta que visible=False, que pode soltar o HWND).
        try:
            page.window.skip_task_bar = True
            page.window.visible = False
            page.update()
        except Exception: pass
        c = sysint.load_config()
        if not c.get("tray_hint_shown"):
            c["tray_hint_shown"] = True; sysint.save_config(c)
            try:
                sysint.notify("Haylou S40",
                              t("tray_hint") if i18n else "Continua rodando na bandeja. Clique no ícone pra abrir; botão direito → Sair.")
            except Exception: pass
    def _on_window_event(e):
        # Flet 0.85: o evento usa e.type (WindowEventType), cujo value é "close".
        # (versões antigas usavam e.data — cobrimos as duas pra robustez)
        et = getattr(e, "type", None)
        val = getattr(et, "value", et)  # enum -> "close"
        if val == "close" or getattr(e, "data", None) == "close":
            hide_window()
    page.window.on_event = _on_window_event

    try:
        tray["icon"] = sysint.make_tray(
            on_show=show_window,
            on_anc=lambda: on_anc(1),
            on_transp=lambda: on_anc(2),
            on_normal=lambda: on_anc(0),
            on_quit=quit_app,
            get_mode=lambda: state["mode"],
            get_batt=lambda: state["batt"],     # bateria no tooltip
            on_cycle=None,                  # clique no ícone cicla o ANC
        )
    except Exception:
        pass  # tray é bônus — se falhar, app segue normal


    threading.Thread(target=worker.run,daemon=True).start()

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import json
        from presence import connected_s40
        with open(sys.argv[-1],"w") as out:
            json.dump(dict(connected=bool(connected_s40(sysint.load_config().get("device_addr"))),runtime=True),out)
        sys.exit(0)

    # trava de instância única: se já há uma janela aberta, foca ela e sai
    # (evita 2+ cópias brigando pela única conexão BLE)
    if not sysint.acquire_single_instance():
        sysint.focus_existing_window("Haylou S40")
        sys.exit(0)
    try:
        ft.run(main,view=ft.AppView.FLET_APP_HIDDEN if "--tray" in sys.argv else ft.AppView.FLET_APP)
    finally:
        sys.stderr = open(os.devnull, "w")
        os._exit(0)


