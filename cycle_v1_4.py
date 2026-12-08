import csv
import ipaddress
import math
import queue
import sys
import uuid
from pathlib import Path
from functools import partial
from datetime import datetime
from record_rules import sequential_ips, validate_po, report_path, copy_value
from cycle_rules import FAIL_LIMIT, overall_result
from batch_summary import BatchSummary, packaged_smoke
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

FONT_FAMILY = "Consolas"
ON_COLOR = "#ff00d4"
FONT_TITLE = (FONT_FAMILY, 12, "bold")  # 群組區塊標題
FONT_HEADER = (FONT_FAMILY, 10)         # 表格標頭
FONT_CELL = (FONT_FAMILY, 10)           # 表格內容
FONT_BTN = (FONT_FAMILY, 10, "bold")    # 一般按鈕字體
FONT_LOG = (FONT_FAMILY, 10)            # LOG 區塊字體

COLOR_START_BG = "#0052CC"  # Start 按鈕背景 (藍底)
COLOR_START_FG = "#FFFF00"  # Start 按鈕文字 (黃字)

COLOR_STOP_BG = "#D32F2F"   # Stop 按鈕背景 (紅底)
COLOR_STOP_FG = "#00FF00"   # Stop 按鈕文字 (綠字)

COLOR_PROGRESS_FG = "#165C16"  # Progress次數文字 (深綠色)

DEFAULT_HEADER_BG = "#DDFFB6"  # 預設標頭背景色
DEFAULT_HEADER_FG = "#000000"  # 預設標頭文字色

PORT_COLUMNS = [
    {"name": "Port", "width": 4, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "EN", "width": 2, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "DUT Name", "width": 10, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "DUT IP", "width": 14, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "MAC Address", "width": 17, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "OFF(s)", "width": 6, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "ON(s)", "width": 6, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "Cycles", "width": 6, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "Fast", "width": 4, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "Fail-Stop", "width": 9, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "Elapsed Time", "width": 13, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
    {"name": "Progress", "width": 8, "anchor": "center", "fg": "#008800", "bg": DEFAULT_HEADER_BG},
    {"name": "OK", "width": 5, "anchor": "center", "fg": "#0000ff", "bg": DEFAULT_HEADER_BG},
    {"name": "Fail", "width": 5, "anchor": "center", "fg": "#FF0000", "bg": DEFAULT_HEADER_BG},
    {"name": "Control", "width": 9, "anchor": "center", "fg": "#000000", "bg": DEFAULT_HEADER_BG},
]


# ==============================================================================
#  🖥️ 主程式邏輯區
# ==============================================================================

class PowerJigApp:

    def __init__(self, root):
        self.root = root
        self.root.title("8-Port Power Cycle Test Tool V1.6")
        self.root.geometry("1300x780")
        self.root.protocol("WM_DELETE_WINDOW", self.close_app)
        self.record_dir = (Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent) / "records"
        self.record_dir.mkdir(exist_ok=True)
        self.record_root = self.record_dir
        self.active_po = ""
        self.batch_ports = {}
        self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.log_lock = threading.Lock()
        self.ui_queue = queue.Queue()
        self.root.after(50, self.drain_ui)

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
        self.log("Cycle V1.6 started")

    def close_app(self):
        if any(self.port_running) or (self.cycle_thread and self.cycle_thread.is_alive()):
            messagebox.showwarning("Warning", "Stop active tests before closing.")
            return
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.close()
        self.root.destroy()

    def setup_custom_fonts(self):
        style = ttk.Style()
        style.configure(".", font=FONT_CELL)
        style.configure("TLabelframe.Label", font=FONT_TITLE)
        style.configure("TButton", font=FONT_BTN, padding=3)

    def ui_call(self, fn, *args, **kwargs):
        if threading.current_thread() is threading.main_thread():
            fn(*args, **kwargs)
        else:
            self.ui_queue.put((fn, args, kwargs))

    def drain_ui(self):
        for _ in range(250):
            try:
                fn, args, kwargs = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            fn(*args, **kwargs)
        self.root.after(50, self.drain_ui)

    def require_ack(self, cmd):
        if self.send_cmd_sync(cmd) != "ACK:" + cmd:
            raise RuntimeError(f"MCU ACK not confirmed for {cmd}")

    def set_result_color(self, p, result):
        color = {"PASS": "#16a34a", "FAIL": "#dc2626", "ABORTED": "#fde047", "ERROR": "#fde047", "TESTING": "white"}[result]
        self.ui_call(self.ui_ports[p]["entry_ip"].config, background=color,
                     readonlybackground=color, foreground="white" if result in ("PASS", "FAIL") else "black")

    def log(self, msg):
        timestamp = time.strftime("[%Y-%m-%d %H:%M:%S] ")
        full_msg = timestamp + msg + "\n"
        with self.log_lock:
            for kind in ("Execution", "Debug") if ("TX:" in msg or "Ping" in msg or "ERROR" in msg) else ("Execution",):
                try:
                    with (self.record_dir / f"{kind}_{self.session_id}.log").open("a", encoding="utf-8") as f:
                        f.write(full_msg)
                except OSError:
                    pass
        self.ui_call(self.append_log, full_msg)

    def append_log(self, full_msg):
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
            messagebox.showwarning("Warning", "No log entries to save.")
            return
        
        filename = self.record_dir / f"Log_{uuid.uuid4().hex[:12]}.txt"
        try:
            with open(filename, "w", encoding="utf-8-sig") as f:
                f.write(log_content)
            self.log(f"[System] Log saved to: {filename}")
            messagebox.showinfo("Success", f"Log saved to:\n{filename}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save log: {e}")

    def send_cmd_sync(self, cmd):
        with self.lock:
            if self.serial_port and self.serial_port.is_open:
                try:
                    self.serial_port.reset_input_buffer()
                    self.serial_port.write((cmd + "\r\n").encode("utf-8"))
                    time.sleep(0.02)

                    raw_bytes = self.serial_port.readline()
                    resp = raw_bytes.decode("utf-8", errors="ignore").strip()

                    self.log(f"TX: {cmd} | MCU RX: {resp or 'NO RESPONSE'}")
                    return resp
                except Exception as e:
                    self.log(f"[Communication error] {e}")
            return ""

    def manual_command(self, cmd):
        if any(self.port_running) or (self.cycle_thread and self.cycle_thread.is_alive()):
            messagebox.showwarning("Warning", "Stop active tests first.")
            return
        try:
            self.require_ack(cmd)
            for p in range(8):
                self.set_port_label_color(p, cmd == "ALL:1")
        except RuntimeError as exc:
            messagebox.showerror("MCU error", str(exc))

    def cmd_reset_mcu(self):
        self.manual_command("RESET")

    def refresh_ports(self):
        ports = serial.tools.list_ports.comports()
        port_list = [port.device for port in ports]
        self.combo_ports["values"] = port_list
        if port_list:
            self.combo_ports.current(0)

    def toggle_connect(self):
        if any(self.port_running) or (self.cycle_thread and self.cycle_thread.is_alive()):
            messagebox.showwarning("Warning", "Stop active tests before disconnecting.")
            return
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.close()
            self.btn_connect.config(text="Connect MCU")
            self.set_global_btn_state("disabled")
            self.log("Serial port disconnected")
        else:
            port = self.combo_ports.get()
            baud = self.combo_baud.get()
            if not port:
                messagebox.showerror("Error", "Select a valid COM port.")
                return
            try:
                self.serial_port = serial.Serial(port, int(baud), timeout=1, write_timeout=1)
                self.btn_connect.config(text="Disconnect")
                self.set_global_btn_state("normal")
                self.log(f"Connected to {port} (Baudrate: {baud})")
                self.cmd_reset_mcu()
            except Exception as e:
                messagebox.showerror("Connection failed", str(e))

    def set_global_btn_state(self, state):
        self.btn_init.config(state=state)
        self.btn_all_on.config(state=state)
        self.btn_all_off.config(state=state)
        self.btn_cycle_start.config(state=state if self.var_cycle_enable.get() else "disabled")
        for p in range(8):
            if not self.var_cycle_enable.get():
                self.ui_ports[p]["btn_start"].config(state="normal" if state == "normal" else "disabled")

        self.update_stop_all_btn_state()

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
        self.ui_call(p_ui["lbl_duration"].config, text=self.format_duration(elapsed))

    def create_widgets(self):
        top_frame = ttk.LabelFrame(self.root, text=" Connection & Global Control ")
        top_frame.pack(fill="x", padx=12, pady=4)

        ttk.Label(top_frame, text="COM Port:", font=FONT_HEADER).grid(row=0, column=0, padx=(10, 2), pady=3)
        self.combo_ports = ttk.Combobox(top_frame, state="readonly", width=10, font=FONT_CELL)
        self.combo_ports.grid(row=0, column=1, padx=5, pady=3)

        btn_refresh = ttk.Button(top_frame, text="Refresh", command=self.refresh_ports)
        btn_refresh.grid(row=0, column=2, padx=5, pady=3)

        ttk.Label(top_frame, text="Baud Rate:", font=FONT_HEADER).grid(row=0, column=3, padx=(15, 2), pady=3)
        self.combo_baud = ttk.Combobox(top_frame, values=["9600", "38400", "57600", "115200"], state="readonly", width=10, font=FONT_CELL)
        self.combo_baud.set("115200")
        self.combo_baud.grid(row=0, column=4, padx=5, pady=3)

        self.btn_connect = ttk.Button(top_frame, text="Connect MCU", command=self.toggle_connect)
        self.btn_connect.grid(row=0, column=5, padx=(15, 10), pady=3)

        self.btn_init = ttk.Button(top_frame, text="RESET MCU", command=self.cmd_reset_mcu, state="disabled")
        self.btn_init.grid(row=0, column=6, padx=5, pady=3)

        self.btn_all_on = ttk.Button(top_frame, text="ALL ON", command=lambda: self.manual_command("ALL:1"), state="disabled")
        self.btn_all_on.grid(row=0, column=7, padx=5, pady=3)

        self.btn_all_off = ttk.Button(top_frame, text="ALL OFF", command=lambda: self.manual_command("ALL:0"), state="disabled")
        self.btn_all_off.grid(row=0, column=8, padx=5, pady=3)

        ttk.Label(top_frame, text="PO No.:", font=FONT_HEADER).grid(row=1, column=0, padx=5, pady=3)
        self.entry_po = ttk.Entry(top_frame, width=24)
        self.entry_po.grid(row=1, column=1, columnspan=2, sticky="ew", padx=5)
        self.lbl_record_path = ttk.Label(top_frame, text="Record Path: records / (PO required)")
        self.lbl_record_path.grid(row=1, column=3, columnspan=6, sticky="w", padx=5)
        self.entry_po.bind("<KeyRelease>", self.preview_po)

        # ================= 2. CYCLE MODE Control區塊 =================
        cycle_frame = ttk.LabelFrame(self.root, text=" CYCLE MODE (Sequential Test) ")
        cycle_frame.pack(fill="x", padx=12, pady=4)

        row1_frame = ttk.Frame(cycle_frame)
        row1_frame.pack(fill="x", padx=5, pady=1)

        self.var_cycle_enable = tk.BooleanVar(value=False)
        self.chk_cycle_enable = ttk.Checkbutton(
            row1_frame, text="Enable Cycle", variable=self.var_cycle_enable, command=self.toggle_cycle_mode_ui
        )
        self.chk_cycle_enable.pack(side="left", padx=(5, 10))

        self.var_cycle_seq = tk.BooleanVar(value=True)
        self.chk_cycle_seq = ttk.Checkbutton(
            row1_frame, text="Sequential", variable=self.var_cycle_seq, command=self.toggle_cycle_seq_ui
        )
        self.chk_cycle_seq.pack(side="left", padx=8)

        self.var_cycle_ping_en = tk.BooleanVar(value=False)
        self.chk_cycle_ping = ttk.Checkbutton(
            row1_frame, text="Ping", variable=self.var_cycle_ping_en, command=self.toggle_cycle_ping_ui
        )
        self.chk_cycle_ping.pack(side="left", padx=8)

        self.var_cycle_mode = tk.StringVar(value="OFF_FIRST")
        r_off_first = ttk.Radiobutton(row1_frame, text="OFF before ON", variable=self.var_cycle_mode, value="OFF_FIRST")
        r_on_first = ttk.Radiobutton(row1_frame, text="ON before OFF", variable=self.var_cycle_mode, value="ON_FIRST")
        r_off_first.pack(side="left", padx=(10, 5))
        r_on_first.pack(side="left", padx=5)

        ttk.Label(row1_frame, text="Switch (ms):", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.entry_cycle_ms = ttk.Entry(row1_frame, width=6, font=FONT_CELL, justify="center")
        self.entry_cycle_ms.insert(0, "15")
        self.entry_cycle_ms.pack(side="left", padx=2)

        ttk.Label(row1_frame, text="Dwell (s):", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.entry_cycle_dwell = ttk.Entry(row1_frame, width=6, font=FONT_CELL, justify="center")
        self.entry_cycle_dwell.insert(0, "3")
        self.entry_cycle_dwell.pack(side="left", padx=2)

        row2_frame = ttk.Frame(cycle_frame)
        row2_frame.pack(fill="x", padx=5, pady=1)

        ttk.Label(row2_frame, text="Ports:", font=FONT_HEADER).pack(side="left", padx=(5, 10))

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
        row3_frame.pack(fill="x", padx=5, pady=1)

        ttk.Label(row3_frame, text="IP:", font=FONT_HEADER).pack(side="left", padx=(5, 2))
        self.entry_cycle_ip = ttk.Entry(row3_frame, width=15, font=FONT_CELL, justify="center", state="disabled")
        self.entry_cycle_ip.config(state="normal")
        self.entry_cycle_ip.insert(0, "192.168.1.100")
        self.entry_cycle_ip.config(state="disabled")
        self.entry_cycle_ip.pack(side="left", padx=5)

        ttk.Label(row3_frame, text="Ping Delay (s):", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.entry_cycle_delay_ping = ttk.Entry(row3_frame, width=6, font=FONT_CELL, justify="center", state="disabled")
        self.entry_cycle_delay_ping.config(state="normal")
        self.entry_cycle_delay_ping.insert(0, "5")
        self.entry_cycle_delay_ping.config(state="disabled")
        self.entry_cycle_delay_ping.pack(side="left", padx=5)

        ttk.Label(row3_frame, text="Cycles:", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.entry_cycle_loops = ttk.Entry(row3_frame, width=6, font=FONT_CELL, justify="center")
        self.entry_cycle_loops.insert(0, "0")
        self.entry_cycle_loops.pack(side="left", padx=5)

        ttk.Label(row3_frame, text="Progress:", font=FONT_HEADER).pack(side="left", padx=(10, 2))
        self.lbl_cycle_progress = ttk.Label(
            row3_frame, text="---", font=FONT_HEADER, foreground=COLOR_PROGRESS_FG
        )
        self.lbl_cycle_progress.pack(side="left", padx=(2, 5))

        self.lbl_cycle_pass = ttk.Label(row3_frame, text="Pass: 0", font=FONT_HEADER, foreground="blue")
        self.lbl_cycle_pass.pack(side="left", padx=(8, 2))

        self.lbl_cycle_fail = ttk.Label(row3_frame, text="Fail: 0", font=FONT_HEADER, foreground="red")
        self.lbl_cycle_fail.pack(side="left", padx=(2, 10))

        self.btn_cycle_start = ttk.Button(row3_frame, text="Start Test", command=self.start_cycle_mode, state="disabled")
        self.btn_cycle_start.pack(side="left", padx=(10, 5))

        self.btn_cycle_stop = ttk.Button(row3_frame, text="Stop Test", command=self.stop_cycle_mode, state="disabled")
        self.btn_cycle_stop.pack(side="left", padx=5)

        # ================= 3. 8-PORT Independent Port Test =================
        ports_frame = ttk.LabelFrame(self.root, text=" 8-Port Independent Port Test ")
        ports_frame.pack(anchor="w", padx=12, pady=4)

        self.batch_buttons = {}
        for col_idx, col_info in enumerate(PORT_COLUMNS):
            ports_frame.columnconfigure(col_idx, weight=0)

            fg_color = col_info.get("fg", DEFAULT_HEADER_FG)
            bg_color = col_info.get("bg", DEFAULT_HEADER_BG)

            batch_keys = {1: "var_enable", 2: "entry_name", 3: "entry_ip", 5: "entry_off_t",
                          6: "entry_on_t", 7: "entry_loops", 8: "var_fast", 9: "var_failstop"}
            if col_idx in batch_keys or col_idx == 14:
                key = batch_keys.get(col_idx, "control")
                if key == "control":
                    command = self.toggle_all_tests
                elif key.startswith("entry_"):
                    command = partial(self.copy_batch_parameter, key)
                else:
                    command = partial(self.toggle_all_options, key)
                button = tk.Button(ports_frame, text="Start ALL" if key == "control" else col_info["name"],
                                   font=FONT_HEADER, width=col_info["width"], command=command,
                                   state="disabled" if key == "control" else "normal")
                button.grid(row=0, column=col_idx, padx=2, pady=6, sticky="ew")
                self.batch_buttons[key] = button
                continue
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
            lbl_port.grid(row=row_idx, column=0, padx=2, pady=1)
            p_data["lbl_port"] = lbl_port

            p_data["var_enable"] = tk.BooleanVar(value=True)
            p_data["chk_enable"] = ttk.Checkbutton(ports_frame, variable=p_data["var_enable"])
            p_data["chk_enable"].grid(row=row_idx, column=1, padx=2, pady=1)

            p_data["entry_name"] = ttk.Entry(ports_frame, width=PORT_COLUMNS[2]["width"], font=FONT_CELL, justify="center")
            p_data["entry_name"].insert(0, f"DUT_{i}")
            p_data["entry_name"].grid(row=row_idx, column=2, padx=2, pady=1)

            p_data["entry_ip"] = tk.Entry(ports_frame, width=PORT_COLUMNS[3]["width"], font=FONT_CELL, justify="center")
            p_data["entry_ip"].insert(0, f"192.168.1.{100+i}")
            p_data["entry_ip"].grid(row=row_idx, column=3, padx=2, pady=1)
            p_data["entry_ip"].bind("<KeyRelease>", lambda event, p=i: self.set_result_color(p, "TESTING") if not self.port_running[p] else None)

            p_data["lbl_mac"] = ttk.Label(ports_frame, text="--", font=FONT_CELL, anchor=PORT_COLUMNS[4]["anchor"], width=PORT_COLUMNS[4]["width"])
            p_data["lbl_mac"].grid(row=row_idx, column=4, padx=2, pady=1)

            p_data["entry_off_t"] = ttk.Entry(ports_frame, width=PORT_COLUMNS[5]["width"], font=FONT_CELL, justify="center")
            p_data["entry_off_t"].insert(0, "10")
            p_data["entry_off_t"].grid(row=row_idx, column=5, padx=2, pady=1)

            p_data["entry_on_t"] = ttk.Entry(ports_frame, width=PORT_COLUMNS[6]["width"], font=FONT_CELL, justify="center")
            p_data["entry_on_t"].insert(0, "100")
            p_data["entry_on_t"].grid(row=row_idx, column=6, padx=2, pady=1)

            p_data["entry_loops"] = ttk.Entry(ports_frame, width=PORT_COLUMNS[7]["width"], font=FONT_CELL, justify="center")
            # 🎯 Cycles預設值改為 1000
            p_data["entry_loops"].insert(0, "1000")
            p_data["entry_loops"].grid(row=row_idx, column=7, padx=2, pady=1)

            p_data["var_fast"] = tk.BooleanVar(value=False)
            p_data["chk_fast"] = ttk.Checkbutton(ports_frame, variable=p_data["var_fast"], command=lambda p=i: self.toggle_fast_test_ui(p))
            p_data["chk_fast"].grid(row=row_idx, column=8, padx=2, pady=1)

            p_data["entry_on_t"].config(state="normal")

            p_data["var_failstop"] = tk.BooleanVar(value=False)
            p_data["chk_failstop"] = ttk.Checkbutton(ports_frame, variable=p_data["var_failstop"])
            p_data["chk_failstop"].grid(row=row_idx, column=9, padx=2, pady=1)

            p_data["lbl_duration"] = ttk.Label(ports_frame, text="---", font=FONT_CELL, anchor=PORT_COLUMNS[10]["anchor"], width=PORT_COLUMNS[10]["width"])
            p_data["lbl_duration"].grid(row=row_idx, column=10, padx=2, pady=1)

            p_data["lbl_counter"] = ttk.Label(ports_frame, text="0", font=FONT_HEADER, foreground=COLOR_PROGRESS_FG, anchor=PORT_COLUMNS[11]["anchor"], width=PORT_COLUMNS[11]["width"])
            p_data["lbl_counter"].grid(row=row_idx, column=11, padx=2, pady=1)

            p_data["lbl_ok"] = ttk.Label(ports_frame, text="0", font=FONT_HEADER, foreground="blue", anchor=PORT_COLUMNS[12]["anchor"], width=PORT_COLUMNS[12]["width"])
            p_data["lbl_ok"].grid(row=row_idx, column=12, padx=2, pady=1)

            p_data["lbl_fail"] = ttk.Label(ports_frame, text="0", font=FONT_HEADER, foreground="red", anchor=PORT_COLUMNS[13]["anchor"], width=PORT_COLUMNS[13]["width"])
            p_data["lbl_fail"].grid(row=row_idx, column=13, padx=2, pady=1)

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
            btn_ctrl.grid(row=row_idx, column=14, padx=2, pady=1)
            p_data["btn_start"] = btn_ctrl

            self.ui_ports.append(p_data)

            if i < 7:
                sep = ttk.Separator(ports_frame, orient="horizontal")
                sep.grid(row=row_idx + 1, column=0, columnspan=15, sticky="ew", pady=1)

        self.btn_stop_all_ports = ttk.Button(ports_frame, text="Stop ALL Ports", command=self.stop_all_ports, state="disabled")
        self.btn_stop_all_ports.grid(row=18, column=0, columnspan=15, pady=4, padx=10, sticky="ew")

        # ================= 4. LOG 顯示區塊 =================
        log_frame = ttk.LabelFrame(self.root, text=" MCU Communication & Test Log ")
        log_frame.pack(fill="both", expand=True, padx=12, pady=(2, 8))

        log_ctrl_frame = ttk.Frame(log_frame)
        log_ctrl_frame.pack(fill="x", padx=6, pady=2)

        btn_clear_log = ttk.Button(log_ctrl_frame, text="Clear Log", command=self.clear_log)
        btn_clear_log.pack(side="left", padx=2)

        btn_save_log = ttk.Button(log_ctrl_frame, text="Save Log", command=self.save_log)
        btn_save_log.pack(side="left", padx=8)

        log_text_container = ttk.Frame(log_frame)
        log_text_container.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        self.log_text = tk.Text(log_text_container, height=5, font=FONT_LOG, state="disabled", wrap="word")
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
        if any(self.port_running) or (self.cycle_thread and self.cycle_thread.is_alive()):
            self.var_cycle_enable.set(not any(self.port_running))
            return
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

        self.update_stop_all_btn_state()

    def toggle_cycle_seq_ui(self):
        is_seq = self.var_cycle_seq.get()
        for ent in self.cycle_port_entries:
            ent.config(state="disabled" if is_seq else "normal")

    def toggle_cycle_ping_ui(self):
        is_ping = self.var_cycle_ping_en.get()
        self.entry_cycle_ip.config(state="normal" if is_ping else "disabled")
        self.entry_cycle_delay_ping.config(state="normal" if is_ping else "disabled")

    def start_cycle_mode(self):
        if any(self.port_running) or (self.cycle_thread and self.cycle_thread.is_alive()):
            return
        selected_ports = [i for i in range(8) if self.cycle_port_vars[i].get()]
        if not selected_ports:
            messagebox.showwarning("Warning", "Select at least one port.")
            return

        port_sequence = []
        if self.var_cycle_seq.get():
            port_sequence = sorted(selected_ports)
        else:
            user_orders = []
            for p in selected_ports:
                val_str = self.cycle_port_entries[p].get().strip()
                if not val_str.isdigit():
                    messagebox.showerror("Error", f"PB{p}  order must be a positive integer.")
                    return
                user_orders.append((int(val_str), p))

            order_nums = [item[0] for item in user_orders]
            if len(order_nums) != len(set(order_nums)):
                messagebox.showerror("Error", "Duplicate sequence numbers.")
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
            messagebox.showerror("Error", "Check numeric settings.")
            return

        if not self.prepare_po():
            return
        self.cycle_running = True
        self.entry_po.config(state="readonly")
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
        self.root.after(100, self.wait_cycle_idle)

    def stop_cycle_mode(self):
        self.cycle_running = False
        for p in range(8):
            self.set_cycle_chk_color(p, False)
        self.log("Cycle Mode stop requested...")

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
        self.log(f"=== CYCLE MODE Start | Sequence: {seq_str} | Mode: {mode} | Switch interval: {config['ms_interval']}ms | Dwell: {config['dwell_time']}s ===")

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
                    try:
                        ping_ok = self.ping_host(target_ip)
                    except Exception as exc:
                        self.log(f"Cycle Ping ERROR: {exc}")
                        ping_fail_flag.set()
                        break
                    if ping_ok:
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
                self.ui_call(self.lbl_cycle_progress.config, text=f"{current_cycle} / {total_loops}")
            else:
                self.ui_call(self.lbl_cycle_progress.config, text=f"{current_cycle}")

            self.log(f"--- Start CYCLE {current_cycle} ---")
            cycle_start_time = time.strftime("%H:%M:%S")

            ping_fail_flag.clear()
            current_monitoring_active[0] = False

            for p in seq:
                self.ui_call(self.set_cycle_chk_color, p, False)

            first_port = seq[0]
            active_current_port[0] = first_port
            self.send_cmd_sync(f"SET:PB{first_port}:1")
            self.ui_call(self.set_cycle_chk_color, first_port, True)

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
                    self.ui_call(self.set_cycle_chk_color, curr_p, False)
                    time.sleep(ms_delay)
                    self.send_cmd_sync(f"SET:PB{next_p}:1")
                    self.ui_call(self.set_cycle_chk_color, next_p, True)
                else:
                    self.send_cmd_sync(f"SET:PB{next_p}:1")
                    self.ui_call(self.set_cycle_chk_color, next_p, True)
                    time.sleep(ms_delay)
                    self.send_cmd_sync(f"SET:PB{curr_p}:0")
                    self.ui_call(self.set_cycle_chk_color, curr_p, False)

            current_monitoring_active[0] = False

            if not self.cycle_running and not ping_fail_flag.is_set():
                break
            if ping_fail_flag.is_set():
                cycle_status = "FAIL"
                failed_at_port = f"PB{active_current_port[0]}"
                self.send_cmd_sync(f"SET:PB{active_current_port[0]}:0")
                self.ui_call(self.set_cycle_chk_color, active_current_port[0], False)

            for p in seq:
                self.ui_call(self.set_cycle_chk_color, p, False)

            cycle_end_time = time.strftime("%H:%M:%S")

            if cycle_status == "PASS":
                pass_count += 1
                self.ui_call(self.lbl_cycle_pass.config, text=f"Pass: {pass_count}")
                self.log(f"CYCLE {current_cycle}: PASS | Time: {cycle_start_time} ~ {cycle_end_time}")
            else:
                fail_count += 1
                self.ui_call(self.lbl_cycle_fail.config, text=f"Fail: {fail_count}")
                self.log(f"CYCLE {current_cycle}: FAIL | Time: {cycle_start_time} ~ {cycle_end_time} | Fail at {failed_at_port}")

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
            self.ui_call(self.set_cycle_chk_color, p, False)

        self.cycle_running = False
        self.ui_call(self.btn_cycle_start.config, state="normal")
        self.ui_call(self.btn_cycle_stop.config, state="disabled")
        self.log("=== CYCLE MODE Test ended ===")

    def generate_cycle_csv_report(self, config, start_t, stop_t, records):
        filename = report_path(self.record_dir, "Report_CycleMode", start_t)
        seq_str = "->".join([f"PB{p}" for p in config["sequence"]])
        try:
            with open(filename, "x", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["=== CYCLE MODE Test Report ==="])
                writer.writerow(["PO No.", getattr(self, "active_po", "")])
                writer.writerow(["Sequence:", seq_str])
                writer.writerow(["Switch Mode:", "OFF before ON" if config["mode"] == "OFF_FIRST" else "ON before OFF"])
                writer.writerow(["Switch (ms):", config["ms_interval"]])
                writer.writerow(["Dwell (s):", config["dwell_time"]])
                writer.writerow(["Ping Monitor:", "Enabled" if config["ping_enabled"] else "Disabled"])
                if config["ping_enabled"]:
                    writer.writerow(["Target IP:", config["ip"]])
                    writer.writerow(["Ping Delay (s):", config["delay_ping"]])
                writer.writerow(["Start Time:", start_t])
                writer.writerow(["End Time:", stop_t])
                writer.writerow(["Executed Cycles:", len(records)])
                writer.writerow([])
                writer.writerow(["Cycle", "Time Range", "Result", "Remarks"])

                for r in records:
                    writer.writerow([f"CYCLE {r['cycle']}", r["time_range"], r["result"], r["fail_info"]])

            self.log(f"[Report] Cycle Mode report {filename} saved.")
        except Exception as e:
            self.log(f"[Report error] Cycle export failed: {e}")

    # ==============================================================================
    #  8-PORT 獨立測試邏輯（已修正：先ON $\rightarrow$ Ping $\rightarrow$ OFF $\rightarrow$ 綠字變色）
    # ==============================================================================

    def set_port_label_color(self, p, is_on):
        self.ui_call(self.ui_ports[p]["lbl_port"].config, foreground=ON_COLOR if is_on else "#000000")

    def toggle_fast_test_ui(self, p):
        is_fast = self.ui_ports[p]["var_fast"].get()
        self.ui_ports[p]["entry_on_t"].config(state="disabled" if is_fast else "normal")

    def reset_port_ui(self, p):
        p_data = self.ui_ports[p]
        self.set_result_color(p, "TESTING")
        p_data["lbl_mac"].config(text="--")
        p_data["lbl_duration"].config(text="---")
        p_data["lbl_counter"].config(text="0")
        p_data["lbl_ok"].config(text="0")
        p_data["lbl_fail"].config(text="0")

    def toggle_port_test(self, p):
        dut_name = self.ui_ports[p]["entry_name"].get().strip()

        if self.port_running[p]:
            confirm = messagebox.askyesno("Confirm Stop", f"Stop PB{p} ({dut_name})?", icon="warning")
            if confirm:
                self.port_stop_requested[p] = True
                self.log(f"[Port PB{p}] Stop requested...")
        else:
            if not self.ui_ports[p]["var_enable"].get():
                messagebox.showwarning("Warning", f"Enable PB{p} first.")
                return

            if self.var_cycle_enable.get() or not self.serial_port or not self.serial_port.is_open or (self.cycle_thread and self.cycle_thread.is_alive()):
                messagebox.showwarning("Warning", "Connect MCU and stop Cycle Mode first.")
                return
            try:
                config = self.port_config(p)
            except ValueError as exc:
                messagebox.showerror("Invalid settings", str(exc))
                return
            if self.prepare_po():
                self.start_port(p, config)

    def port_config(self, p):
        u = self.ui_ports[p]
        try:
            ip = str(ipaddress.IPv4Address(u["entry_ip"].get().strip()))
            off, on = float(u["entry_off_t"].get()), float(u["entry_on_t"].get())
            loops = int(u["entry_loops"].get())
            if not all(math.isfinite(x) and x >= 0 for x in (off, on)) or loops <= 0:
                raise ValueError("Invalid duration or cycle count")
        except ValueError as exc:
            raise ValueError(f"PB{p}: {exc}") from exc
        return (u["entry_name"].get().strip(), ip, off, on, loops,
                u["var_fast"].get(), u["var_failstop"].get())

    def start_port(self, p, config):
        if self.port_running[p]:
            return
        u = self.ui_ports[p]
        self.reset_port_ui(p)
        for key in ("entry_name", "entry_ip", "entry_off_t", "entry_on_t", "entry_loops"):
            u[key].config(state="readonly")
        for key in ("chk_enable", "chk_fast", "chk_failstop"):
            u[key].config(state="disabled")
        self.port_running[p] = True
        self.port_stop_requested[p] = False
        u["btn_start"].config(text="Stop", bg=COLOR_STOP_BG, fg=COLOR_STOP_FG,
                              activebackground=COLOR_STOP_BG, activeforeground=COLOR_STOP_FG)
        self.update_stop_all_btn_state()
        t = threading.Thread(target=self.run_single_port_test, args=(p, config), daemon=True)
        self.port_threads[p] = t
        try:
            t.start()
        except RuntimeError as exc:
            self.set_result_color(p, "ERROR")
            self.finish_port_test(p)
            self.log(f"[PB{p}] Thread start failed: {exc}")
            raise

    def preview_po(self, event=None):
        try:
            po = validate_po(self.entry_po.get())
        except ValueError:
            po = "(PO required or invalid)"
        self.lbl_record_path.config(text=f"Record Path: records / {po}")

    def prepare_po(self):
        try:
            po = validate_po(self.entry_po.get())
            if any(self.port_running) or self.cycle_running or (self.cycle_thread and self.cycle_thread.is_alive()):
                if po != self.active_po:
                    raise ValueError("Cannot change PO during a test.")
                return True
            folder = self.record_root / po
            folder.mkdir(parents=True, exist_ok=True)
            if folder.resolve().parent != self.record_root.resolve():
                raise ValueError("Invalid PO directory.")
            with self.log_lock:
                self.record_dir = folder
                if po != self.active_po:
                    self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                self.active_po = po
            self.preview_po()
            self.log(f"PO selected: {po}")
            return True
        except (ValueError, OSError) as exc:
            messagebox.showerror("Invalid PO", str(exc))
            return False

    def wait_cycle_idle(self):
        if self.cycle_thread and self.cycle_thread.is_alive():
            self.root.after(100, self.wait_cycle_idle)
        else:
            self.update_stop_all_btn_state()

    def copy_batch_parameter(self, key):
        if any(self.port_running) or self.var_cycle_enable.get():
            return
        try:
            raw = self.ui_ports[0][key].get()
            values = sequential_ips(raw) if key == "entry_ip" else [copy_value(key, raw)] * 8
        except ValueError as exc:
            messagebox.showerror("Invalid settings", str(exc))
            return
        for p, value in enumerate(values):
            entry = self.ui_ports[p][key]
            if entry.get() == value:
                continue
            state = str(entry.cget("state"))
            entry.config(state="normal")
            entry.delete(0, "end")
            entry.insert(0, value)
            entry.config(state=state)
            self.reset_port_ui(p)

    def toggle_all_options(self, key):
        if any(self.port_running) or self.var_cycle_enable.get():
            return
        value = not all(u[key].get() for u in self.ui_ports)
        for p, u in enumerate(self.ui_ports):
            u[key].set(value)
            if key == "var_fast":
                self.toggle_fast_test_ui(p)

    def toggle_all_tests(self):
        if any(self.port_running):
            self.stop_all_ports()
            return
        if (self.var_cycle_enable.get() or not self.serial_port or not self.serial_port.is_open
                or (self.cycle_thread and self.cycle_thread.is_alive())):
            return
        selected = [p for p, u in enumerate(self.ui_ports) if u["var_enable"].get()]
        if not selected:
            messagebox.showwarning("Warning", "Enable at least one port.")
            return
        try:
            configs = [(p, self.port_config(p)) for p in selected]
            if len({config[1] for _, config in configs}) != len(configs):
                raise ValueError("Duplicate DUT IP addresses among enabled ports.")
        except ValueError as exc:
            messagebox.showerror("Invalid settings", str(exc))
            return
        if not self.prepare_po():
            return
        try:
            batch = BatchSummary(self.record_dir, self.active_po, configs)
            batch.save()
        except Exception as exc:
            self.log(f"[Summary ERROR] Cannot create batch report: {exc}")
            messagebox.showerror("Summary error", str(exc))
            return
        self.batch_ports.update({p: batch for p in selected})
        self.log(f"[Summary] Created {batch.path}")
        self.log(f"Start ALL requested: {selected}")
        started = set()
        try:
            for p, config in configs:
                self.start_port(p, config)
                started.add(p)
        except RuntimeError as exc:
            for p in set(selected) - started:
                self.batch_ports.pop(p, None)
                batch.not_started(p, str(exc))
            self.save_batch_summary(batch)
            for p in range(8):
                if self.port_running[p]:
                    self.port_stop_requested[p] = True
            messagebox.showerror("Start ALL failed", str(exc))

    def stop_all_ports(self):
        confirm = messagebox.askyesno("Confirm Stop ALL", "Stop all running ports?", icon="warning")
        if confirm:
            for p in range(8):
                if self.port_running[p]:
                    self.port_stop_requested[p] = True
            self.log("Stop ALL requested.")

    def update_stop_all_btn_state(self):
        any_running = any(self.port_running)
        self.btn_stop_all_ports.config(state="normal" if any_running else "disabled")
        independent = not self.var_cycle_enable.get()
        connected = bool(self.serial_port and self.serial_port.is_open)
        self.entry_po.config(state="readonly" if any_running or self.cycle_running or (self.cycle_thread and self.cycle_thread.is_alive()) else "normal")
        for key in self.batch_buttons:
            if key == "control":
                continue
            self.batch_buttons[key].config(state="normal" if independent and not any_running else "disabled")
        self.batch_buttons["control"].config(text="Stop ALL" if any_running else "Start ALL",
            state="normal" if any_running or (independent and connected) else "disabled")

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

        res = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, **kwargs)
        # Windows unreachable messages can return zero; require a real IPv4 echo reply.
        output = res.stdout.decode("ascii", errors="ignore")
        ok = res.returncode == 0 and bool(re.search(r"\bTTL[= ]\s*\d+", output, re.IGNORECASE))
        self.log(f"Ping {host}: {'OK' if ok else 'LOST'}")
        return ok

    def get_mac_address(self, ip):
        try:
            kwargs = {}
            if platform.system().lower() == "windows":
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.wShowWindow = subprocess.SW_HIDE
                kwargs["startupinfo"] = startupinfo
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

            res = subprocess.run(["arp", "-a", ip], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, **kwargs)
            out = res.stdout.decode("big5", errors="ignore")
            mac_match = re.search(r"([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})", out)
            if mac_match:
                return mac_match.group(0).upper()
        except Exception:
            pass
        return "UNKNOWN"

    def run_single_port_test(self, p, config):
        p_ui = self.ui_ports[p]
        dut_name, ip, off_time, on_time, total_loops, is_fast, fail_stop = config
        start_timestamp = time.time()
        start_time_str = time.strftime("%Y-%m-%d %H:%M:%S")
        pass_cnt = fail_cnt = 0
        records = []
        captured_mac = "UNKNOWN"
        held_on = False
        error = ""
        self.log(f"[PB{p}] Start {dut_name} | IP {ip} | cycles {total_loops}")
        try:
            for loop in range(1, total_loops + 1):
                if self.port_stop_requested[p]:
                    break
                t_on_start = time.strftime("%H:%M:%S")
                self.require_ack(f"SET:PB{p}:1")
                self.set_port_label_color(p, True)
                samples = []
                if is_fast:
                    consecutive_ok = 0
                    deadline = time.monotonic() + 10 + on_time
                    while time.monotonic() < deadline and not self.port_stop_requested[p]:
                        ok = self.ping_host(ip)
                        samples.append(ok)
                        consecutive_ok = consecutive_ok + 1 if ok else 0
                        if consecutive_ok >= 3:
                            break
                        if not self.responsive_sleep(p, 1, start_timestamp, p_ui):
                            break
                    ping_pass = consecutive_ok >= 3
                else:
                    if not self.responsive_sleep(p, on_time, start_timestamp, p_ui):
                        break
                    for _ in range(4):
                        if self.port_stop_requested[p]:
                            break
                        samples.append(self.ping_host(ip))
                        self.update_duration_ui(p_ui, start_timestamp)
                    ping_pass = len(samples) == 4 and any(samples)
                if self.port_stop_requested[p]:
                    break
                t_on_end = time.strftime("%H:%M:%S")
                if ping_pass and captured_mac == "UNKNOWN":
                    captured_mac = self.get_mac_address(ip)
                    self.ui_call(p_ui["lbl_mac"].config, text=captured_mac)
                received = sum(samples)
                lost = len(samples) - received
                pass_cnt += int(ping_pass)
                fail_cnt += int(not ping_pass)
                result = "PASS" if ping_pass else "FAIL"
                record = {"loop": loop, "on_time": f"{t_on_start} ~ {t_on_end}",
                          "off_time": "Not completed", "result": result,
                          "sent": len(samples), "received": received, "lost": lost,
                          "ping_info": f"{received} / {lost}",
                          "samples": " ".join("OK" if x else "LOST" for x in samples),
                          "acc_fail": fail_cnt, "completed": False}
                records.append(record)
                self.ui_call(p_ui["lbl_ok"].config, text=str(pass_cnt))
                self.ui_call(p_ui["lbl_fail"].config, text=str(fail_cnt))
                self.ui_call(p_ui["lbl_counter"].config, text=str(loop))
                self.set_result_color(p, overall_result(fail_cnt, False, False))
                self.log(f"[PB{p}] Cycle {loop}: {result} | Ping {received} / {lost} | Acc FAIL {fail_cnt}")
                if fail_stop and fail_cnt > FAIL_LIMIT:
                    held_on = True
                    record["off_time"] = "Skipped: Fail-Stop (ON retained)"
                    self.log(f"[PB{p}] Fail-Stop: power ON retained for analysis")
                    break
                t_off_start = time.strftime("%H:%M:%S")
                self.require_ack(f"SET:PB{p}:0")
                self.set_port_label_color(p, False)
                completed = self.responsive_sleep(p, off_time, start_timestamp, p_ui)
                record["off_time"] = f"{t_off_start} ~ {time.strftime('%H:%M:%S')}"
                record["completed"] = completed
                if not completed:
                    break
        except Exception as exc:
            error = str(exc)
            self.log(f"[PB{p}] ERROR: {error}")
        finally:
            if not held_on and (error or self.port_stop_requested[p]):
                try:
                    self.require_ack(f"SET:PB{p}:0")
                    self.set_port_label_color(p, False)
                except Exception as exc:
                    error += f" | OFF not confirmed: {exc}"
                    self.log(f"[PB{p}] {error}")
            completed = len(records) == total_loops and all(r["completed"] for r in records)
            overall = overall_result(fail_cnt, completed, bool(error))
            if overall == "TESTING":
                overall = "ABORTED"
            self.set_result_color(p, overall)
            self.generate_csv_report(p, dut_name, ip, captured_mac, is_fast, off_time, on_time,
                                     start_time_str, time.strftime("%Y-%m-%d %H:%M:%S"), total_loops,
                                     records, overall, error, held_on)
            self.ui_call(self.finish_port_test, p, held_on or bool(error))

    def finish_port_test(self, p, held_on=False):
        self.port_running[p] = False
        self.port_stop_requested[p] = False
        if not held_on:
            self.set_port_label_color(p, False)
        u = self.ui_ports[p]
        for key in ("entry_name", "entry_ip", "entry_off_t", "entry_on_t", "entry_loops", "chk_enable", "chk_fast", "chk_failstop"):
            u[key].config(state="normal")
        self.toggle_fast_test_ui(p)
        btn = self.ui_ports[p]["btn_start"]
        btn.config(text="Start", bg=COLOR_START_BG, fg=COLOR_START_FG, activebackground=COLOR_START_BG, activeforeground=COLOR_START_FG)

        self.update_stop_all_btn_state()
        self.log(f"=== [PB{p}] Test ended/stopped ===")

    def generate_csv_report(self, p, dut_name, ip, mac, is_fast, off_time, on_time,
                            start_t, stop_t, total_cycles, records, overall, error, held_on):
        safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", dut_name)[:40]
        mac_token = re.sub(r"[:-]", "", mac).upper()
        if not re.fullmatch(r"[0-9A-F]{12}", mac_token):
            mac_token = "UNKNOWN_MAC"
        filename = report_path(self.record_dir, f"Report_PB{p}_{safe_name}_{mac_token}", start_t)
        metadata = [
                    ["Version", "V1.6"], ["PO No.", getattr(self, "active_po", "")], ["Port", f"PB{p}"], ["Model name", dut_name],
                    ["Fast Mode", "yes" if is_fast else "no"], ["IP", ip], ["MAC", mac],
                    ["ON time (s)", on_time], ["OFF time (s)", off_time],
                    ["Target cycles", total_cycles], ["Evaluated cycles", len(records)],
                    ["Completed cycles", sum(r["completed"] for r in records)],
                    ["PASS", sum(r["result"] == "PASS" for r in records)],
                    ["FAIL", sum(r["result"] == "FAIL" for r in records)],
                    ["Overall Result", overall], ["Error", error], ["Fail-Stop held ON", held_on],
                    ["Start time", start_t], ["Stop time", stop_t],
        ]
        report_error = ""
        try:
            with open(filename, "x", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                for row in metadata + [[],
                    ["Cycle", "ON interval", "OFF interval", "Cycle Result", "Ping Sent", "Ping Received",
                     "Ping Lost", "Ping Info (OK/Lost)", "Packet Loss (%)", "Packet States", "Accumulated Fail", "Cycle Completed"]]:
                    writer.writerow(row)
                for r in records:
                    writer.writerow([r["loop"], r["on_time"], r["off_time"], r["result"], r["sent"],
                                     r["received"], r["lost"], r["ping_info"],
                                     round(100*r["lost"]/r["sent"], 2) if r["sent"] else "N/A",
                                     r["samples"], r["acc_fail"], r["completed"]])
            self.log(f"[Report] Saved {filename} | Overall {overall}")
        except Exception as exc:
            self.set_result_color(p, "ERROR" if overall != "FAIL" else "FAIL")
            self.log(f"[Report ERROR] {exc}")
            report_error = f"CSV export failed: {exc}"
        if p in getattr(self, "batch_ports", {}):
            self.ui_call(self.complete_batch_port, p, metadata, report_error)

    def complete_batch_port(self, p, metadata, report_error):
        batch = self.batch_ports.pop(p, None)
        if batch is not None:
            batch.complete(p, metadata, report_error)
            self.save_batch_summary(batch)

    def save_batch_summary(self, batch):
        try:
            batch.save()
            self.log(f"[Summary] Updated {batch.path}")
        except PermissionError as exc:
            # Excel may hold the original workbook open on Windows.
            original = batch.path
            batch.path = original.with_name(original.stem + "_recovery_" + uuid.uuid4().hex[:8] + ".xlsx")
            try:
                batch.save()
                self.log(f"[Summary] Original locked; latest report saved to {batch.path}")
            except Exception as retry_exc:
                self.log(f"[Summary ERROR] {exc}; recovery failed: {retry_exc}")
                messagebox.showerror("Summary error", str(retry_exc))
        except Exception as exc:
            self.log(f"[Summary ERROR] {exc}")
            messagebox.showerror("Summary error", str(exc))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--summary-smoke-test":
        packaged_smoke(sys.argv[2])
    else:
        root = tk.Tk()
        app = PowerJigApp(root)
        root.mainloop()