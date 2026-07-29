import asyncio
import tkinter as tk
from tkinter import ttk
from bleak import BleakScanner
from pawprint import PawPrintController, Color

class PawPrintApp:
    def __init__(self, root):
        self.root = root
        self.root.title("DG-Lab Paw Print Manager")
        self.root.geometry("500x600")
        
        self.controller = None
        self.is_pressed = False
        
        self.color_map = {
            "Off": Color.OFF, "Yellow": Color.YELLOW, "Red": Color.RED,
            "Purple": Color.PURPLE, "Blue": Color.BLUE, "Cyan": Color.CYAN,
            "Green": Color.GREEN, "White": Color.WHITE
        }
        self.color_names = list(self.color_map.keys())

        self._build_ui()

    def _build_ui(self):
        scan_frame = tk.LabelFrame(self.root, text="Bluetooth Devices", padx=10, pady=10)
        scan_frame.pack(fill="x", padx=10, pady=5)

        self.device_listbox = tk.Listbox(scan_frame, height=8, font=("Arial", 10))
        self.device_listbox.pack(side="left", fill="both", expand=True)

        scrollbar = tk.Scrollbar(scan_frame, orient="vertical", command=self.device_listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.device_listbox.config(yscrollcommand=scrollbar.set)

        btn_frame = tk.Frame(scan_frame)
        btn_frame.pack(side="right", padx=5)
        
        self.scan_btn = tk.Button(btn_frame, text="Scan", command=self.start_scan)
        self.scan_btn.pack(pady=2)
        self.connect_btn = tk.Button(btn_frame, text="Connect", command=self.start_connect)
        self.connect_btn.pack(pady=2)

        status_frame = tk.LabelFrame(self.root, text="Device Status", padx=10, pady=10)
        status_frame.pack(fill="x", padx=10, pady=5)

        self.status_label = tk.Label(status_frame, text="Status: Disconnected", font=("Arial", 12, "bold"), fg="gray")
        self.status_label.pack()
        self.battery_label = tk.Label(status_frame, text="Battery: N/A", font=("Arial", 10))
        self.battery_label.pack()

        config_frame = tk.LabelFrame(self.root, text="Visuals Configuration", padx=10, pady=10)
        config_frame.pack(fill="both", expand=True, padx=10, pady=5)

        tk.Label(config_frame, text="Idle Center:").grid(row=0, column=0, sticky="w", pady=2)
        self.idle_center_cb = ttk.Combobox(config_frame, values=self.color_names, width=10, state="readonly")
        self.idle_center_cb.set("Green")
        self.idle_center_cb.grid(row=0, column=1, pady=2)

        tk.Label(config_frame, text="Pressed Center:").grid(row=1, column=0, sticky="w", pady=2)
        self.pressed_center_cb = ttk.Combobox(config_frame, values=self.color_names, width=10, state="readonly")
        self.pressed_center_cb.set("Red")
        self.pressed_center_cb.grid(row=1, column=1, pady=2)

        tk.Label(config_frame, text="Pressed Shoulder 1:").grid(row=2, column=0, sticky="w", pady=2)
        self.pressed_s1_cb = ttk.Combobox(config_frame, values=self.color_names, width=10, state="readonly")
        self.pressed_s1_cb.set("Red")
        self.pressed_s1_cb.grid(row=2, column=1, pady=2)

        tk.Label(config_frame, text="Pressed Shoulder 2:").grid(row=3, column=0, sticky="w", pady=2)
        self.pressed_s2_cb = ttk.Combobox(config_frame, values=self.color_names, width=10, state="readonly")
        self.pressed_s2_cb.set("Yellow")
        self.pressed_s2_cb.grid(row=3, column=1, pady=2)

        self.apply_btn = tk.Button(config_frame, text="Apply Visuals", command=self.apply_visuals, state="disabled")
        self.apply_btn.grid(row=4, column=0, columnspan=2, pady=10)

    def start_scan(self):
        self.device_listbox.delete(0, tk.END)
        self.scan_btn.config(state="disabled")
        asyncio.create_task(self.do_scan())

    async def do_scan(self):
        devices = await BleakScanner.discover(timeout=5.0)
        for d in devices:
            if d.name:
                is_paw = "47L" in d.name or "Paw" in d.name.lower() or "dglab" in d.name.lower()
                prefix = "[PAW PRINT?] " if is_paw else ""
                self.device_listbox.insert(tk.END, f"{prefix}{d.name} ({d.address})")
        self.scan_btn.config(state="normal")

    def start_connect(self):
        selection = self.device_listbox.curselection()
        if not selection:
            return
        
        item = self.device_listbox.get(selection[0])
        mac = item.split("(")[-1].replace(")", "")
        
        self.connect_btn.config(state="disabled")
        asyncio.create_task(self.do_connect(mac))

    async def do_connect(self, mac):
        self.controller = PawPrintController(address=mac)
        self.controller.on_connected = self.on_connected
        self.controller.on_disconnected = self.on_disconnected
        self.controller.on_button_change = self.on_button_change
        self.controller.on_battery_update = self.on_battery_update
        
        try:
            await self.controller.connect()
        except Exception as e:
            self.status_label.config(text=f"Error: {e}", fg="red")
            self.connect_btn.config(state="normal")

    async def on_connected(self, ctrl):
        self.status_label.config(text="Status: Connected", fg="green")
        self.apply_btn.config(state="normal")
        self.connect_btn.config(state="normal")
        self.apply_visuals()

    async def on_disconnected(self, ctrl):
        self.status_label.config(text="Status: Disconnected", fg="gray")
        self.battery_label.config(text="Battery: N/A")
        self.apply_btn.config(state="disabled")

    async def on_button_change(self, ctrl, is_pressed):
        self.is_pressed = is_pressed
        if is_pressed:
            self.status_label.config(text="Status: PRESSED", fg="red")
        else:
            self.status_label.config(text="Status: Connected", fg="green")
        # Автоматически меняем цвета при изменении состояния кнопки
        self.apply_visuals()

    def on_battery_update(self, ctrl, percent):
        self.battery_label.config(text=f"Battery: {percent}%")

    def apply_visuals(self):
        if not self.controller or not self.controller.is_connected:
            return
            
        idle_c = self.color_map[self.idle_center_cb.get()]
        pressed_c = self.color_map[self.pressed_center_cb.get()]
        s1 = self.color_map[self.pressed_s1_cb.get()]
        s2 = self.color_map[self.pressed_s2_cb.get()]

        # ИСПОЛЬЗУЕМ ПРАВИЛЬНЫЕ АРГУМЕНТЫ ДЛЯ БИБЛИОТЕКИ
        if self.is_pressed:
            asyncio.create_task(self.controller.set_button_visuals(
                main_color=pressed_c, 
                shoulder_color1=s1, 
                shoulder_color2=s2, 
                blink_speed=2
            ))
        else:
            # В покое просто зажигаем центр, боковые гасим
            asyncio.create_task(self.controller.set_button_visuals(
                main_color=idle_c, 
                shoulder_color1=Color.OFF, 
                shoulder_color2=None, 
                blink_speed=0
            ))

# --- Магия интеграции Tkinter + Asyncio ---
async def main_loop():
    root = tk.Tk()
    app = PawPrintApp(root)
    
    while True:
        try:
            root.update()
            await asyncio.sleep(0.01)
            
            # ПРОВЕРЯЕМ, ЗАКРЫТО ЛИ ОКНО
            if not root.winfo_exists():
                break
                
        except tk.TclError:
            # Окно было закрыто крестиком
            break
            
    # Очистка перед выходом
    if app.controller and app.controller.is_connected:
        await app.controller.disconnect()

if __name__ == "__main__":
    asyncio.run(main_loop())