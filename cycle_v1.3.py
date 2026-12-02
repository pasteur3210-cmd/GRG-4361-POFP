import csv
import os
import platform
import re
import subprocess
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk
import serial
import serial.tools.list_ports


# ==============================================================================
#  🛠️ 全局 UI 與字型顏色參數設定區
# ==============================================================================

FONT_FAMILY = "JetBrains Mono Light"
ON_COLOR = "#ff00d4"
FONT_TITLE = (FONT_FAMILY, 12, "bold")  # 群組區塊標題
FONT_HEADER = (FONT_FAMILY, 12)         # 表格標頭
FONT_CELL = (FONT_FAMILY, 11)           # 表格內容
FONT_BTN = (FONT_FAMILY, 11, "bold")    # 一般按鈕字體
FONT_LOG = (FONT_FAMILY, 10)            # LOG 區塊字體

COLOR_START_BG = "#0052CC"  # Start 按鈕背景 (藍底)
COLOR_START_FG = "#FFFF00"  # Start 按鈕文字 (黃字)

COLOR_STOP_BG = "#D32F2F"   # Stop 按鈕背景 (紅底)
COLOR_STOP_FG = "#00FF00"   # Stop 按鈕文字 (綠字)

COLOR_PROGRESS_FG = "#165C16"  # 進度次數文字 (深綠色)

DEFAULT_HEADER_BG = "#DDFFB6"  # 預設標頭背景色
DEFAULT_HEADER_FG = "#000000"  # 預設標頭文字色

PORT_COLUMNS = [
    {"name": "Port", "width": 4, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "EN", "width": 2, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "DUT Name", "width": 10, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "DUT IP", "width": 14, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "MAC Address", "width": 17, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "關機(s)", "width": 6, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "開機(s)", "width": 6, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "測試次數", "width": 6, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "快測", "width": 3, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "除錯", "width": 3, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "測試時間", "width": 13, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "進度", "width": 5, "anchor": "center", "fg": "#008800", "bg": DEFAULT_HEADER_BG},
    {"name": "OK", "width": 5, "anchor": "center", "fg": "#0000ff", "bg": DEFAULT_HEADER_BG},
    {"name": "Fail", "width": 5, "anchor": "center", "fg": "#FF0000", "bg": DEFAULT_HEADER_BG},
    {"name": "控制", "width": 6, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
]


# ==============================================================================
#  🖥️ 主程式邏輯區
# ==============================================================================

class PowerJigApp:

    def __init__(self, root):
        self.root = root
        self.root.title("8-Port 網通設備開關機治具控制系統")
        self.root.geometry("1300x980")

        self.setup_custom_fonts()

        self.serial_port = None
        self.lock = threading.Lock()

        self.port_threads = [None] * 8
        self.port_running = [False] * 8
        self.port_stop_requested = [False] * 8

        # Cycle Mode 狀態變數
        self.cycle_running = False
        self.cycle_thread = None

        self.create_widgets()
        self.refresh_ports()

    def setup_custom_fonts(self):
        font_path = os.path.join(os.path.dirname(__file__), "JetBrainsMono-Light.ttf")
        if os.path.exists(font_path) and platform.system() == "Windows":
            import ctypes
            ctypes.windll.gdi32.AddFontResourceExW(font_path, 0x10, 0)

        style = ttk.Style()
        style.configure(".", font=FONT_CELL)
        style.configure("TLabelframe.Label", font=FONT_TITLE)
        style.configure("TButton", font=FONT_BTN, padding=3)

    def log(self, msg):
        timestamp = time.strftime("[%Y-%m-%d %H:%M:%S] ")
        full_msg = timestamp + msg + "\n"
        self.log_text.config(state="normal")
        self.log_text.insert(tk.END, full_msg)
        self.log_text.see(tk.END)
        self.log_text.config(state="disabled")

    def clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", tk.END)
        self.log_text.config(state="disabled")

    def save_log(self):
        log_content = self.log_text.get("1.0", tk.END).strip()
        if not log_content:
            messagebox.showwarning("警告", "目前沒有任何 Log 紀錄可以儲存！")
            return
        
        filename = f"Log_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        try:
            with open(filename, "w", encoding="utf-8-sig") as f:
                f.write(log_content)
            self.log(f"[系統] Log 已成功儲存至檔案: {filename}")
            messagebox.showinfo("成功", f"Log 已經成功儲存為:\n{filename}")
        except Exception as e:
            messagebox.showerror("錯誤", f"儲存 Log 失敗: {e}")

    def send_cmd_sync(self, cmd):
        with self.lock:
            if self.serial_port and self.serial_port.is_open:
                try:
                    self.serial_port.reset_input_buffer()
                    self.serial_port.write((cmd + "\r\n").encode("utf-8"))
                    time.sleep(0.02)

                    raw_bytes = self.serial_port.readline()
                    resp = raw_bytes.decode("utf-8", errors="ignore").strip()

                    if resp:
                        self.log(f"發送: {cmd} | MCU回應: {resp}")
                    return resp
                except Exception as e:
                    self.log(f"[通訊錯誤] {e}")
            return ""

    def cmd_reset_mcu(self):
        self.send_cmd_sync("RESET")

    def refresh_ports(self):
        ports = serial.tools.list_ports.comports()
        port_list = [port.device for port in ports]
        self.combo_ports["values"] = port_list
        if port_list:
            self.combo_ports.current(0)

    def toggle_connect(self):
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.close()
            self.btn_connect.config(text="連線 MCU")
            self.set_global_btn_state("disabled")
            self.log("已中斷串口連線")
        else:
            port = self.combo_ports.get()
            baud = self.combo_baud.get()
            if not port:
                messagebox.showerror("錯誤", "請選擇有效的 COM Port！")
                return
            try:
                self.serial_port = serial.Serial(port, int(baud), timeout=1)
                self.btn_connect.config(text="斷開連線")
                self.set_global_btn_state("normal")
                self.log(f"成功連線至 {port} (Baudrate: {baud})")
                self.cmd_reset_mcu()
            except Exception as e:
                messagebox.showerror("連線失敗", str(e))

    def set_global_btn_state(self, state):
        self.btn_init.config(state=state)
        self.btn_all_on.config(state=state)
        self.btn_all_off.config(state=state)
        self.btn_cycle_start.config(state=state if self.var_cycle_enable.get() else "disabled")
        for p in range(8):
            if not self.var_cycle_enable.get():
                self.ui_ports[p]["btn_start"].config(state="normal" if state == "normal" else "disabled")

    def responsive_sleep(self, p, seconds, start_time, p_ui):
        steps = int(seconds * 10)
        for _ in range(steps):
            if self.port_stop_requested[p]:
                return False
            time.sleep(0.1)
            self.update_duration_ui(p_ui, start_time)

        remainder = seconds - (steps * 0.1)
        if remainder > 0:
            time.sleep(remainder)
            self.update_duration_ui(p_ui, start_time)

        return not self.port_stop_requested[p]

    def format_duration(self, elapsed_seconds):
        elapsed_seconds = int(elapsed_seconds)
        days = elapsed_seconds // 86400
        hours = (elapsed_seconds % 86400) // 3600
        minutes = (elapsed_seconds % 3600) // 60
        seconds = elapsed_seconds % 60

        if days > 0:
            return f"{days}D:{hours}H:{minutes}M:{seconds}S"
        elif hours > 0:
            return f"{hours}H:{minutes}M:{seconds}S"
        elif minutes > 0:
            return f"{minutes}M:{seconds}S"
        else:
            return f"{seconds}S"

    def update_duration_ui(self, p_ui, start_time):
        elapsed = time.time() - start_time
        p_ui["lbl_duration"].config(text=self.format_duration(elapsed))

    def create_widgets(self):
        top_frame = ttk.LabelFrame(self.root, text=" 系統連線與全局控制 ")
        top_frame.pack(fill="x", padx=12, pady=4)

        ttk.Label(top_frame, text="COM Port:", font=FONT_HEADER).grid(row=0, column=0, padx=(10, 2), pady=6)
        self.combo_ports = ttk.Combobox(top_frame, state="readonly", width=10, font=FONT_CELL)
        self.combo_ports.grid(row=0, column=1, padx=5, pady=6)

        btn_refresh = ttk.Button(top_frame, text="重新整理", command=self.refresh_ports)
        btn_refresh.grid(row=0, column=2, padx=5, pady=6)

        ttk.Label(top_frame, text="Baud Rate:", font=FONT_HEADER).grid(row=0, column=3, padx=(15, 2), pady=6)
        self.combo_baud = ttk.Combobox(top_frame, values=["9600", "38400", "57600", "115200"], state="readonly", width=10, font=FONT_CELL)
        self.combo_baud.set("115200")
        self.combo_baud.grid(row=0, column=4, padx=5, pady=6)

        self.btn_connect = ttk.Button(top_frame, text="連線 MCU", command=self.toggle_connect)
        self.btn_connect.grid(row=0, column=5, padx=(15, 10), pady=6)

        self.btn_init = ttk.Button(top_frame, text="RESET MCU", command=self.cmd_reset_mcu, state="disabled")
        self.btn_init.grid(row=0, column=6, padx=5, pady=6)

        self.btn_all_on = ttk.Button(top_frame, text="ALL ON", command=lambda: self.send_cmd_sync("ALL:1"), state="disabled")
        self.btn_all_on.grid(row=0, column=7, padx=5, pady=6)

        self.btn_all_off = ttk.Button(top_frame, text="ALL OFF", command=lambda: self.send_cmd_sync("ALL:0"), state="disabled")
        self.btn_all_off.grid(row=0, column=8, padx=5, pady=6)

        # ================= 2. CYCLE MODE 控制區塊 =================
        cycle_frame = ttk.LabelFrame(self.root, text=" CYCLE MODE (高優先權順序測試) ")
        cycle_frame.pack(fill="x", padx=12, pady=4)

        row1_frame = ttk.Frame(cycle_frame)
        row1_frame.pack(fill="x", padx=5, pady=3)

        self.var_cycle_enable = tk.BooleanVar(value=False)
        self.chk_cycle_enable = ttk.Checkbutton(
            row1_frame, text="啟用循環", variable=self.var_cycle_enable, command=self.toggle_cycle_mode_ui
        )
        self.chk_cycle_enable.pack(side="left", padx=(5, 10))

        self.var_cycle_seq = tk.BooleanVar(value=True)
        self.chk_cycle_seq = ttk.Checkbutton(
            row1_frame, text="順序測試", variable=self.var_cycle_seq, command=self.toggle_cycle_seq_ui
        )
        self.chk_cycle_seq.pack(side="left", padx=8)

        self.var_cycle_ping_en = tk.BooleanVar(value=False)
        self.chk_cycle_ping = ttk.Checkbutton(
            row1_frame, text="Ping", variable=self.var_cycle_ping_en, command=self.toggle_cycle_ping_ui
        )
        self.chk_cycle_ping.pack(side="left", padx=8)

        self.var_cycle_mode = tk.StringVar(value="OFF_FIRST")
        r_off_first = ttk.Radiobutton(row1_frame, text="先關後開", variable=self.var_cycle_mode, value="OFF_FIRST")
        r_on_first = ttk.Radiobutton(row1_frame, text="先開後關", variable=self.var_cycle_mode, value="ON_FIRST")
        r_off_first.pack(side="left", padx=(10, 5))
        r_on_first.pack(side="left", padx=5)

        ttk.Label(row1_frame, text="切換速度(ms):", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.entry_cycle_ms = ttk.Entry(row1_frame, width=6, font=FONT_CELL, justify="center")
        self.entry_cycle_ms.insert(0, "15")
        self.entry_cycle_ms.pack(side="left", padx=2)

        ttk.Label(row1_frame, text="駐留時間(s):", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.entry_cycle_dwell = ttk.Entry(row1_frame, width=6, font=FONT_CELL, justify="center")
        self.entry_cycle_dwell.insert(0, "3")
        self.entry_cycle_dwell.pack(side="left", padx=2)

        row2_frame = ttk.Frame(cycle_frame)
        row2_frame.pack(fill="x", padx=5, pady=3)

        ttk.Label(row2_frame, text="對應Port:", font=FONT_HEADER).pack(side="left", padx=(5, 10))

        self.cycle_port_vars = []
        self.cycle_port_entries = []
        self.cycle_chks = []

        for i in range(8):
            p_box = ttk.Frame(row2_frame)
            p_box.pack(side="left", padx=6)

            var = tk.BooleanVar(value=False)
            chk = ttk.Checkbutton(p_box, text=f"PB{i}", variable=var)
            chk.pack(side="left")

            ent = ttk.Entry(p_box, width=3, font=FONT_CELL, justify="center", state="disabled")
            ent.pack(side="left", padx=(2, 0))

            self.cycle_port_vars.append(var)
            self.cycle_port_entries.append(ent)
            self.cycle_chks.append(chk)

        row3_frame = ttk.Frame(cycle_frame)
        row3_frame.pack(fill="x", padx=5, pady=3)

        ttk.Label(row3_frame, text="IP:", font=FONT_HEADER).pack(side="left", padx=(5, 2))
        self.entry_cycle_ip = ttk.Entry(row3_frame, width=15, font=FONT_CELL, justify="center", state="disabled")
        self.entry_cycle_ip.insert(0, "192.168.1.100")
        self.entry_cycle_ip.pack(side="left", padx=5)

        ttk.Label(row3_frame, text="延遲Ping(秒):", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.entry_cycle_delay_ping = ttk.Entry(row3_frame, width=6, font=FONT_CELL, justify="center", state="disabled")
        self.entry_cycle_delay_ping.insert(0, "5")
        self.entry_cycle_delay_ping.pack(side="left", padx=5)

        ttk.Label(row3_frame, text="測試次數:", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.entry_cycle_loops = ttk.Entry(row3_frame, width=6, font=FONT_CELL, justify="center")
        self.entry_cycle_loops.insert(0, "0")
        self.entry_cycle_loops.pack(side="left", padx=5)

        ttk.Label(row3_frame, text="進度:", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.lbl_cycle_progress = ttk.Label(
            row3_frame, text="---", font=FONT_HEADER, foreground=COLOR_PROGRESS_FG
        )
        self.lbl_cycle_progress.pack(side="left", padx=(2, 5))

        self.lbl_cycle_pass = ttk.Label(row3_frame, text="Pass: 0", font=FONT_HEADER, foreground="blue")
        self.lbl_cycle_pass.pack(side="left", padx=(8, 2))

        self.lbl_cycle_fail = ttk.Label(row3_frame, text="Fail: 0", font=FONT_HEADER, foreground="red")
        self.lbl_cycle_fail.pack(side="left", padx=(2, 10))

        self.btn_cycle_start = ttk.Button(row3_frame, text="開始測試", command=self.start_cycle_mode, state="disabled")
        self.btn_cycle_start.pack(side="left", padx=(10, 5))

        self.btn_cycle_stop = ttk.Button(row3_frame, text="停止測試", command=self.stop_cycle_mode, state="disabled")
        self.btn_cycle_stop.pack(side="left", padx=5)

        # ================= 3. 8-PORT 獨立測試控制台 =================
        ports_frame = ttk.LabelFrame(self.root, text=" 8-Port 獨立測試控制台 ")
        ports_frame.pack(anchor="w", padx=12, pady=4)

        for col_idx, col_info in enumerate(PORT_COLUMNS):
            ports_frame.columnconfigure(col_idx, weight=0)

            fg_color = col_info.get("fg", DEFAULT_HEADER_FG)
            bg_color = col_info.get("bg", DEFAULT_HEADER_BG)

            lbl_header = tk.Label(
                ports_frame,
                text=col_info["name"],
                font=FONT_HEADER,
                anchor=col_info["anchor"],
                width=col_info["width"],
                fg=fg_color,
                bg=bg_color,
                relief="flat",
            )
            lbl_header.grid(row=0, column=col_idx, padx=2, pady=6, sticky="ew")

        sep_header = ttk.Separator(ports_frame, orient="horizontal")
        sep_header.grid(row=1, column=0, columnspan=15, sticky="ew", pady=(0, 2))

        self.ui_ports = []
        for i in range(8):
            row_idx = 2 + (i * 2)
            p_data = {}

            lbl_port = ttk.Label(ports_frame, text=f"PB{i}", font=FONT_HEADER, anchor=PORT_COLUMNS[0]["anchor"], width=PORT_COLUMNS[0]["width"])
            lbl_port.grid(row=row_idx, column=0, padx=2, pady=3)
            p_data["lbl_port"] = lbl_port

            p_data["var_enable"] = tk.BooleanVar(value=False)
            p_data["chk_enable"] = ttk.Checkbutton(ports_frame, variable=p_data["var_enable"])
            p_data["chk_enable"].grid(row=row_idx, column=1, padx=2, pady=3)

            p_data["entry_name"] = ttk.Entry(ports_frame, width=PORT_COLUMNS[2]["width"], font=FONT_CELL, justify="center")
            p_data["entry_name"].insert(0, f"DUT_{i}")
            p_data["entry_name"].grid(row=row_idx, column=2, padx=2, pady=3)

            p_data["entry_ip"] = ttk.Entry(ports_frame, width=PORT_COLUMNS[3]["width"], font=FONT_CELL, justify="center")
            p_data["entry_ip"].insert(0, f"192.168.1.{100+i}")
            p_data["entry_ip"].grid(row=row_idx, column=3, padx=2, pady=3)

            p_data["lbl_mac"] = ttk.Label(ports_frame, text="--", font=FONT_CELL, anchor=PORT_COLUMNS[4]["anchor"], width=PORT_COLUMNS[4]["width"])
            p_data["lbl_mac"].grid(row=row_idx, column=4, padx=2, pady=3)

            p_data["entry_off_t"] = ttk.Entry(ports_frame, width=PORT_COLUMNS[5]["width"], font=FONT_CELL, justify="center")
            p_data["entry_off_t"].insert(0, "10")
            p_data["entry_off_t"].grid(row=row_idx, column=5, padx=2, pady=3)

            p_data["entry_on_t"] = ttk.Entry(ports_frame, width=PORT_COLUMNS[6]["width"], font=FONT_CELL, justify="center")
            p_data["entry_on_t"].insert(0, "100")
            p_data["entry_on_t"].grid(row=row_idx, column=6, padx=2, pady=3)

            p_data["entry_loops"] = ttk.Entry(ports_frame, width=PORT_COLUMNS[7]["width"], font=FONT_CELL, justify="center")
            # 🎯 測試次數預設值改為 1000
            p_data["entry_loops"].insert(0, "1000")
            p_data["entry_loops"].grid(row=row_idx, column=7, padx=2, pady=3)

            p_data["var_fast"] = tk.BooleanVar(value=True)
            p_data["chk_fast"] = ttk.Checkbutton(ports_frame, variable=p_data["var_fast"], command=lambda p=i: self.toggle_fast_test_ui(p))
            p_data["chk_fast"].grid(row=row_idx, column=8, padx=2, pady=3)

            p_data["entry_on_t"].config(state="disabled")

            p_data["var_failstop"] = tk.BooleanVar(value=True)
            p_data["chk_failstop"] = ttk.Checkbutton(ports_frame, variable=p_data["var_failstop"])
            p_data["chk_failstop"].grid(row=row_idx, column=9, padx=2, pady=3)

            p_data["lbl_duration"] = ttk.Label(ports_frame, text="---", font=FONT_CELL, anchor=PORT_COLUMNS[10]["anchor"], width=PORT_COLUMNS[10]["width"])
            p_data["lbl_duration"].grid(row=row_idx, column=10, padx=2, pady=3)

            p_data["lbl_counter"] = ttk.Label(ports_frame, text="0", font=FONT_HEADER, foreground=COLOR_PROGRESS_FG, anchor=PORT_COLUMNS[11]["anchor"], width=PORT_COLUMNS[11]["width"])
            p_data["lbl_counter"].grid(row=row_idx, column=11, padx=2, pady=3)

            p_data["lbl_ok"] = ttk.Label(ports_frame, text="0", font=FONT_HEADER, foreground="blue", anchor=PORT_COLUMNS[12]["anchor"], width=PORT_COLUMNS[12]["width"])
            p_data["lbl_ok"].grid(row=row_idx, column=12, padx=2, pady=3)

            p_data["lbl_fail"] = ttk.Label(ports_frame, text="0", font=FONT_HEADER, foreground="red", anchor=PORT_COLUMNS[13]["anchor"], width=PORT_COLUMNS[13]["width"])
            p_data["lbl_fail"].grid(row=row_idx, column=13, padx=2, pady=3)

            btn_ctrl = tk.Button(
                ports_frame,
                text="Start",
                font=FONT_BTN,
                bg=COLOR_START_BG,
                fg=COLOR_START_FG,
                activebackground=COLOR_START_BG,
                activeforeground=COLOR_START_FG,
                width=PORT_COLUMNS[14]["width"],
                command=lambda p=i: self.toggle_port_test(p),
                state="disabled",
                relief="raised",
                bd=2,
            )
            btn_ctrl.grid(row=row_idx, column=14, padx=2, pady=3)
            p_data["btn_start"] = btn_ctrl

            self.ui_ports.append(p_data)

            if i < 7:
                sep = ttk.Separator(ports_frame, orient="horizontal")
                sep.grid(row=row_idx + 1, column=0, columnspan=15, sticky="ew", pady=1)

        self.btn_stop_all_ports = ttk.Button(ports_frame, text="停止所有 Port 測試 (Stop ALL)", command=self.stop_all_ports, state="disabled")
        self.btn_stop_all_ports.grid(row=18, column=0, columnspan=15, pady=8, padx=10, sticky="ew")

        # ================= 4. LOG 顯示區塊 =================
        log_frame = ttk.LabelFrame(self.root, text=" MCU 通訊與測試 Log 紀錄 ")
        log_frame.pack(fill="both", expand=True, padx=12, pady=(2, 8))

        log_ctrl_frame = ttk.Frame(log_frame)
        log_ctrl_frame.pack(fill="x", padx=6, pady=2)

        btn_clear_log = ttk.Button(log_ctrl_frame, text="清除 Log", command=self.clear_log)
        btn_clear_log.pack(side="left", padx=2)

        btn_save_log = ttk.Button(log_ctrl_frame, text="儲存 Log", command=self.save_log)
        btn_save_log.pack(side="left", padx=8)

        log_text_container = ttk.Frame(log_frame)
        log_text_container.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        self.log_text = tk.Text(log_text_container, height=8, font=FONT_LOG, state="disabled", wrap="word")
        log_scrollbar = ttk.Scrollbar(log_text_container, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scrollbar.set)

        self.log_text.pack(side="left", fill="both", expand=True)
        log_scrollbar.pack(side="right", fill="y")

    # ==============================================================================
    #  🔄 CYCLE MODE 相關邏輯
    # ==============================================================================

    def set_cycle_chk_color(self, p, is_on):
        style_name = f"CyclePort{p}.TCheckbutton"
        style = ttk.Style()
        if is_on:
            style.configure(style_name, foreground=ON_COLOR)
        else:
            style.configure(style_name, foreground="#000000")
        self.cycle_chks[p].config(style=style_name)

    def toggle_cycle_mode_ui(self):
        is_cycle = self.var_cycle_enable.get()

        for p in range(8):
            self.ui_ports[p]["chk_enable"].config(state="disabled" if is_cycle else "normal")
            if is_cycle:
                self.ui_ports[p]["btn_start"].config(state="disabled")
            else:
                if self.serial_port and self.serial_port.is_open:
                    self.ui_ports[p]["btn_start"].config(state="normal")

        if self.serial_port and self.serial_port.is_open:
            self.btn_cycle_start.config(state="normal" if is_cycle else "disabled")

    def toggle_cycle_seq_ui(self):
        is_seq = self.var_cycle_seq.get()
        for ent in self.cycle_port_entries:
            ent.config(state="disabled" if is_seq else "normal")

    def toggle_cycle_ping_ui(self):
        is_ping = self.var_cycle_ping_en.get()
        self.entry_cycle_ip.config(state="normal" if is_ping else "disabled")
        self.entry_cycle_delay_ping.config(state="normal" if is_ping else "disabled")

    def start_cycle_mode(self):
        selected_ports = [i for i in range(8) if self.cycle_port_vars[i].get()]
        if not selected_ports:
            messagebox.showwarning("警告", "請至少勾選一個 Port 進行 Cycle 測試！")
            return

        port_sequence = []
        if self.var_cycle_seq.get():
            port_sequence = sorted(selected_ports)
        else:
            user_orders = []
            for p in selected_ports:
                val_str = self.cycle_port_entries[p].get().strip()
                if not val_str.isdigit():
                    messagebox.showerror("錯誤", f"PB{p} 的順序框請填入有效正整數！")
                    return
                user_orders.append((int(val_str), p))

            order_nums = [item[0] for item in user_orders]
            if len(order_nums) != len(set(order_nums)):
                messagebox.showerror("錯誤", "順序輸入框有【重複數字】，請修正後再試！")
                return

            user_orders.sort(key=lambda x: x[0])
            port_sequence = [item[1] for item in user_orders]

        try:
            ms_interval = float(self.entry_cycle_ms.get().strip())
            dwell_time_sec = float(self.entry_cycle_dwell.get().strip())
            total_loops = int(self.entry_cycle_loops.get().strip())
            ping_enabled = self.var_cycle_ping_en.get()
            target_ip = self.entry_cycle_ip.get().strip()
            delay_ping_sec = float(self.entry_cycle_delay_ping.get().strip()) if ping_enabled else 0
        except ValueError:
            messagebox.showerror("錯誤", "請檢查數值欄位（切換速度/駐留時間/測試次數/延遲Ping）格式是否正確！")
            return

        self.cycle_running = True
        self.btn_cycle_start.config(state="disabled")
        self.btn_cycle_stop.config(state="normal")

        if total_loops > 0:
            self.lbl_cycle_progress.config(text=f"0 / {total_loops}")
        else:
            self.lbl_cycle_progress.config(text="0")

        self.lbl_cycle_pass.config(text="Pass: 0")
        self.lbl_cycle_fail.config(text="Fail: 0")

        cycle_config = {
            "sequence": port_sequence,
            "ms_interval": ms_interval,
            "dwell_time": dwell_time_sec,
            "mode": self.var_cycle_mode.get(),
            "total_loops": total_loops,
            "ping_enabled": ping_enabled,
            "ip": target_ip,
            "delay_ping": delay_ping_sec,
        }

        self.cycle_thread = threading.Thread(target=self.run_cycle_mode_thread, args=(cycle_config,), daemon=True)
        self.cycle_thread.start()

    def stop_cycle_mode(self):
        self.cycle_running = False
        for p in range(8):
            self.set_cycle_chk_color(p, False)
        self.log("Cycle Mode 已收到停止請求...")

    def run_cycle_mode_thread(self, config):
        seq = config["sequence"]
        ms_delay = config["ms_interval"] / 1000.0
        dwell_delay = config["dwell_time"]
        mode = config["mode"]
        total_loops = config["total_loops"]
        ping_enabled = config["ping_enabled"]
        target_ip = config["ip"]
        delay_ping = config["delay_ping"]

        seq_str = " -> ".join([f"PB{p}" for p in seq])
        self.log(f"=== CYCLE MODE 開始 | 順序: {seq_str} | 模式: {mode} | 切換速度: {config['ms_interval']}ms | 駐留時間: {config['dwell_time']}s ===")

        report_records = []
        global_start_t = time.strftime("%Y-%m-%d %H:%M:%S")

        pass_count = 0
        fail_count = 0

        ping_fail_flag = threading.Event()
        current_monitoring_active = [False]
        active_current_port = [seq[0]]

        def global_ping_monitor_worker():
            consecutive_fails = 0
            while self.cycle_running:
                if current_monitoring_active[0] and not ping_fail_flag.is_set():
                    if self.ping_host(target_ip):
                        consecutive_fails = 0
                    else:
                        consecutive_fails += 1
                        if consecutive_fails >= 3:
                            ping_fail_flag.set()
                time.sleep(0.5)

        if ping_enabled:
            monitor_thread = threading.Thread(target=global_ping_monitor_worker, daemon=True)
            monitor_thread.start()

        current_cycle = 1
        while self.cycle_running:
            if total_loops > 0 and current_cycle > total_loops:
                break

            if total_loops > 0:
                self.lbl_cycle_progress.config(text=f"{current_cycle} / {total_loops}")
            else:
                self.lbl_cycle_progress.config(text=f"{current_cycle}")

            self.log(f"--- 開始 CYCLE {current_cycle} ---")
            cycle_start_time = time.strftime("%H:%M:%S")

            ping_fail_flag.clear()
            current_monitoring_active[0] = False

            for p in seq:
                self.set_cycle_chk_color(p, False)

            first_port = seq[0]
            active_current_port[0] = first_port
            self.send_cmd_sync(f"SET:PB{first_port}:1")
            self.set_cycle_chk_color(first_port, True)

            t_delay_start = time.time()
            while time.time() - t_delay_start < delay_ping:
                if not self.cycle_running:
                    break
                time.sleep(0.05)

            if not self.cycle_running:
                break

            current_monitoring_active[0] = True

            cycle_status = "PASS"
            failed_at_port = None

            for idx in range(len(seq)):
                curr_p = seq[idx]
                next_p = seq[(idx + 1) % len(seq)]

                active_current_port[0] = curr_p

                t_dwell_start = time.time()
                while time.time() - t_dwell_start < dwell_delay:
                    if not self.cycle_running or ping_fail_flag.is_set():
                        break
                    time.sleep(0.05)

                if not self.cycle_running or ping_fail_flag.is_set():
                    break

                if mode == "OFF_FIRST":
                    self.send_cmd_sync(f"SET:PB{curr_p}:0")
                    self.set_cycle_chk_color(curr_p, False)
                    time.sleep(ms_delay)
                    self.send_cmd_sync(f"SET:PB{next_p}:1")
                    self.set_cycle_chk_color(next_p, True)
                else:
                    self.send_cmd_sync(f"SET:PB{next_p}:1")
                    self.set_cycle_chk_color(next_p, True)
                    time.sleep(ms_delay)
                    self.send_cmd_sync(f"SET:PB{curr_p}:0")
                    self.set_cycle_chk_color(curr_p, False)

            current_monitoring_active[0] = False

            if ping_fail_flag.is_set():
                cycle_status = "FAIL"
                failed_at_port = f"PB{active_current_port[0]}"
                self.send_cmd_sync(f"SET:PB{active_current_port[0]}:0")
                self.set_cycle_chk_color(active_current_port[0], False)

            for p in seq:
                self.set_cycle_chk_color(p, False)

            cycle_end_time = time.strftime("%H:%M:%S")

            if cycle_status == "PASS":
                pass_count += 1
                self.lbl_cycle_pass.config(text=f"Pass: {pass_count}")
                self.log(f"CYCLE {current_cycle}: PASS | 時間: {cycle_start_time} ~ {cycle_end_time}")
            else:
                fail_count += 1
                self.lbl_cycle_fail.config(text=f"Fail: {fail_count}")
                self.log(f"CYCLE {current_cycle}: FAIL | 時間: {cycle_start_time} ~ {cycle_end_time} | Fail at {failed_at_port}")

            record_item = {
                "cycle": current_cycle,
                "time_range": f"{cycle_start_time} ~ {cycle_end_time}",
                "result": cycle_status,
                "fail_info": f"Fail at {failed_at_port}" if cycle_status == "FAIL" else "--"
            }
            report_records.append(record_item)

            if cycle_status == "FAIL":
                break

            current_cycle += 1

        global_stop_t = time.strftime("%Y-%m-%d %H:%M:%S")

        if report_records:
            self.generate_cycle_csv_report(config, global_start_t, global_stop_t, report_records)

        for p in seq:
            self.set_cycle_chk_color(p, False)

        self.cycle_running = False
        self.btn_cycle_start.config(state="normal")
        self.btn_cycle_stop.config(state="disabled")
        self.log("=== CYCLE MODE 測試已結束 ===")

    def generate_cycle_csv_report(self, config, start_t, stop_t, records):
        filename = f"Report_CycleMode_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        seq_str = "->".join([f"PB{p}" for p in config["sequence"]])
        try:
            with open(filename, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["=== CYCLE MODE 測試報表 ==="])
                writer.writerow(["測試順序:", seq_str])
                writer.writerow(["切換模式:", "先關後開" if config["mode"] == "OFF_FIRST" else "先開後關"])
                writer.writerow(["切換速度(ms):", config["ms_interval"]])
                writer.writerow(["駐留時間(s):", config["dwell_time"]])
                writer.writerow(["Ping 監控:", "啟用" if config["ping_enabled"] else "停用"])
                if config["ping_enabled"]:
                    writer.writerow(["Target IP:", config["ip"]])
                    writer.writerow(["延遲 Ping(s):", config["delay_ping"]])
                writer.writerow(["開始時間:", start_t])
                writer.writerow(["結束時間:", stop_t])
                writer.writerow(["總執行 Cycle 數:", len(records)])
                writer.writerow([])
                writer.writerow(["CYCLE 項次", "測試時間區間", "測試結果", "備註說明"])

                for r in records:
                    writer.writerow([f"CYCLE {r['cycle']}", r["time_range"], r["result"], r["fail_info"]])

            self.log(f"[報表] Cycle Mode 報表 {filename} 寫入完成！")
        except Exception as e:
            self.log(f"[報表錯誤] 匯出 Cycle 報表失敗: {e}")

    # ==============================================================================
    #  8-PORT 獨立測試邏輯（已修正：先ON $\rightarrow$ Ping $\rightarrow$ OFF $\rightarrow$ 綠字變色）
    # ==============================================================================

    def set_port_label_color(self, p, is_on):
        if is_on:
            self.ui_ports[p]["lbl_port"].config(foreground=ON_COLOR)
        else:
            self.ui_ports[p]["lbl_port"].config(foreground="#000000")

    def toggle_fast_test_ui(self, p):
        is_fast = self.ui_ports[p]["var_fast"].get()
        self.ui_ports[p]["entry_on_t"].config(state="disabled" if is_fast else "normal")

    def reset_port_ui(self, p):
        p_data = self.ui_ports[p]
        p_data["lbl_mac"].config(text="--")
        p_data["lbl_duration"].config(text="---")
        p_data["lbl_counter"].config(text="0")
        p_data["lbl_ok"].config(text="0")
        p_data["lbl_fail"].config(text="0")

    def toggle_port_test(self, p):
        dut_name = self.ui_ports[p]["entry_name"].get().strip()

        if self.port_running[p]:
            confirm = messagebox.askyesno("停止測試確認", f"您確定要停止 PB{p} ({dut_name}) 的測試流程嗎？", icon="warning")
            if confirm:
                self.port_stop_requested[p] = True
                self.log(f"[Port PB{p}] 使用者已確認停止測試，正在迅速中斷...")
        else:
            if not self.ui_ports[p]["var_enable"].get():
                messagebox.showwarning("警告", f"請先勾選 Enable PB{p}！")
                return

            self.reset_port_ui(p)

            self.port_running[p] = True
            self.port_stop_requested[p] = False

            btn = self.ui_ports[p]["btn_start"]
            btn.config(text="Stop", bg=COLOR_STOP_BG, fg=COLOR_STOP_FG, activebackground=COLOR_STOP_BG, activeforeground=COLOR_STOP_FG)

            self.update_stop_all_btn_state()

            t = threading.Thread(target=self.run_single_port_test, args=(p,), daemon=True)
            self.port_threads[p] = t
            t.start()

    def stop_all_ports(self):
        confirm = messagebox.askyesno("全部停止確認", "您確定要【停止所有 Port】當前正在執行的測試嗎？", icon="warning")
        if confirm:
            for p in range(8):
                if self.port_running[p]:
                    self.port_stop_requested[p] = True
            self.log("已下達【全部停止】指令！")

    def update_stop_all_btn_state(self):
        any_running = any(self.port_running)
        self.btn_stop_all_ports.config(state="normal" if any_running else "disabled")

    def ping_host(self, host):
        param = "-n" if platform.system().lower() == "windows" else "-c"
        timeout_param = ["-w", "1000"] if platform.system().lower() == "windows" else ["-W", "1"]
        command = ["ping", param, "1"] + timeout_param + [host]

        kwargs = {}
        if platform.system().lower() == "windows":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
            kwargs["startupinfo"] = startupinfo
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

        res = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
        return res.returncode == 0

    def get_mac_address(self, ip):
        try:
            kwargs = {}
            if platform.system().lower() == "windows":
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.wShowWindow = subprocess.SW_HIDE
                kwargs["startupinfo"] = startupinfo
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

            res = subprocess.run(["arp", "-a", ip], stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
            out = res.stdout.decode("big5", errors="ignore")
            mac_match = re.search(r"([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})", out)
            if mac_match:
                return mac_match.group(0).upper()
        except Exception:
            pass
        return "UNKNOWN"

    def run_single_port_test(self, p):
        p_ui = self.ui_ports[p]
        dut_name = p_ui["entry_name"].get().strip()
        ip = p_ui["entry_ip"].get().strip()
        try:
            off_time = float(p_ui["entry_off_t"].get())
            on_time = float(p_ui["entry_on_t"].get())
            total_loops = int(p_ui["entry_loops"].get())
        except ValueError:
            self.log(f"[PB{p} 錯誤] 請檢查輸入時間/次數格式！")
            self.finish_port_test(p)
            return

        is_fast = p_ui["var_fast"].get()
        fail_stop = p_ui["var_failstop"].get()

        start_timestamp = time.time()
        start_time_str = time.strftime("%Y-%m-%d %H:%M:%S")

        pass_cnt = 0
        fail_cnt = 0
        records = []
        mac_captured = False
        captured_mac = "UNKNOWN"

        self.log(f"=== [PB{p}] {dut_name} 開始測試 | Target IP: {ip} | 總次數: {total_loops} ===")

        for loop in range(1, total_loops + 1):
            if self.port_stop_requested[p]:
                break

            p_ui["lbl_counter"].config(text=str(loop))

            # ==========================================================
            # 🎯 修正後順序：按下 Start 後，先開機 (ON) $\rightarrow$ 進行 Ping 測試
            # ==========================================================
            t_on_start = time.strftime("%H:%M:%S")
            self.send_cmd_sync(f"SET:PB{p}:1")
            self.set_port_label_color(p, True)  # 🟢 開機時 PB 字體變綠色

            ping_pass = False

            if is_fast:
                consecutive_ok = 0
                fast_start_t = time.time()
                fast_timeout = 10.0 + on_time
                while (time.time() - fast_start_t) < fast_timeout:
                    if self.port_stop_requested[p]:
                        break
                    if self.ping_host(ip):
                        consecutive_ok += 1
                        if consecutive_ok >= 3:
                            ping_pass = True
                            break
                    else:
                        consecutive_ok = 0
                    time.sleep(1)
                    self.update_duration_ui(p_ui, start_timestamp)
            else:
                if not self.responsive_sleep(p, on_time, start_timestamp, p_ui):
                    break

                for retry in range(2):
                    if self.port_stop_requested[p]:
                        break

                    ok_count = 0
                    for _ in range(3):
                        if self.port_stop_requested[p]:
                            break
                        if self.ping_host(ip):
                            ok_count += 1
                        self.update_duration_ui(p_ui, start_timestamp)

                    if ok_count == 3:
                        ping_pass = True
                        if retry > 0:
                            self.log(f"[PB{p}] 第 {loop} 次測試：第一次 Ping 失敗，第二次重試成功！(容錯觸發)")
                        break
                    else:
                        if retry == 0:
                            self.log(f"[PB{p}] 第 {loop} 次測試：第一次 Ping 未全通 ({ok_count}/3)，等待 1 秒後重試 (Retry 1)...")
                            time.sleep(1)

            if self.port_stop_requested[p]:
                break

            t_on_end = time.strftime("%H:%M:%S")

            if ping_pass and not mac_captured:
                captured_mac = self.get_mac_address(ip)
                p_ui["lbl_mac"].config(text=captured_mac)
                mac_captured = True

            res_str = "PASS" if ping_pass else "FAIL"
            if ping_pass:
                pass_cnt += 1
                p_ui["lbl_ok"].config(text=str(pass_cnt))
            else:
                fail_cnt += 1
                p_ui["lbl_fail"].config(text=str(fail_cnt))

            # ==========================================================
            # 🎯 接著執行關機 (OFF) 階段
            # ==========================================================
            t_off_start = time.strftime("%H:%M:%S")
            self.send_cmd_sync(f"SET:PB{p}:0")
            self.set_port_label_color(p, False)  # 🔴 關機時 PB 字體變回原色

            if not self.responsive_sleep(p, off_time, start_timestamp, p_ui):
                break

            t_off_end = time.strftime("%H:%M:%S")

            records.append({"loop": loop, "on_time": f"{t_on_start} ~ {t_on_end}", "off_time": f"{t_off_start} ~ {t_off_end}", "result": res_str})

            self.log(f"[PB{p}] 第 {loop} 次測試結果: {res_str}")

            if not ping_pass and fail_stop:
                self.log(f"[PB{p}] Ping 測試重試後仍失敗且已開啟除錯(Fail-Stop)(電源保持現狀)")
                # Fail-Stop 觸發時保留現狀（如果此時剛好在 OFF，字體保持原色或依照實際狀態）
                break

        self.set_port_label_color(p, False)
        stop_time_str = time.strftime("%Y-%m-%d %H:%M:%S")

        if records:
            self.generate_csv_report(
                p, dut_name, ip, captured_mac, is_fast, off_time, on_time, start_time_str, stop_time_str, len(records), records
            )
        self.finish_port_test(p)

    def finish_port_test(self, p):
        self.port_running[p] = False
        self.port_stop_requested[p] = False
        self.set_port_label_color(p, False)

        btn = self.ui_ports[p]["btn_start"]
        btn.config(text="Start", bg=COLOR_START_BG, fg=COLOR_START_FG, activebackground=COLOR_START_BG, activeforeground=COLOR_START_FG)

        self.update_stop_all_btn_state()
        self.log(f"=== [PB{p}] 測試已結束/中斷 ===")

    def generate_csv_report(
        self, p, dut_name, ip, mac, is_fast, off_time, on_time, start_t, stop_t, total_cycles, records
    ):
        filename = f"Report_PB{p}_{dut_name}.csv"
        try:
            with open(filename, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["Model name:", dut_name])
                writer.writerow(["快速測試:", "yes" if is_fast else "no"])
                writer.writerow(["ip:", ip])
                writer.writerow(["mac:", mac])
                writer.writerow(["on time(s):", "N/A (快速測試)" if is_fast else on_time])
                writer.writerow(["off time(s):", off_time])
                writer.writerow(["test cycle:", total_cycles])
                writer.writerow(["start time:", start_t])
                writer.writerow(["stop time:", stop_t])
                writer.writerow([])
                writer.writerow(["項次", "開機時間段", "關機時間段", "測試結果"])

                for r in records:
                    writer.writerow([f"第{r['loop']}次", r["on_time"], r["off_time"], r["result"]])

            self.log(f"[報表] 檔案 {filename} 寫入完成！")
        except Exception as e:
            self.log(f"[報表錯誤] 匯出 {filename} 失敗: {e}")


if __name__ == "__main__":
    root = tk.Tk()
    app = PowerJigApp(root)
    root.mainloop()