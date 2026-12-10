"""Tkinter launchers; blocking operations never execute on the GUI thread."""
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import tempfile
import uuid
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from core.diagnostics import configure_logging, find_ffmpeg, require_ffmpeg
from security.identity import ensure_identity, load_json, save_json


def shell(title):
    root = tk.Tk()
    root.title(title)
    root.geometry("660x580")
    root.minsize(560, 470)
    panel = ttk.Frame(root, padding=15)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(1, weight=1)
    ttk.Label(panel, text=title, font=("Segoe UI", 17, "bold")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0,14))
    return root, panel


def field(panel, row, label, value="", options=None, secret=False):
    var = tk.StringVar(value=str(value))
    ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", pady=4)
    widget = ttk.Combobox(panel, textvariable=var, values=options, state="readonly") if options else ttk.Entry(panel, textvariable=var, show="*" if secret else "")
    widget.grid(row=row, column=1, sticky="ew", padx=8, pady=4)
    return var


def button(panel, row, text, command, column=0):
    return ttk.Button(panel, text=text, command=command).grid(row=row, column=column, sticky="ew", padx=3, pady=4)


def host_gui():
    import psutil
    from network.server import Server
    directory = Path.home() / "DesktopRemotePlay"
    configure_logging(directory, "host")
    config = load_json(directory / "host.json", {})
    settings = load_json(directory / "gui.json", {})
    root, panel = shell("Desktop Remote Play Host")
    exe = field(panel, 1, "Executable", config.get("executable", ""))
    cap = field(panel, 2, "Capture executable", config.get("capture_executable", ""))
    for row, var in ((1,exe),(2,cap)):
        button(panel,row,"Browse",lambda v=var: v.set(filedialog.askopenfilename(filetypes=[("Windows executable","*.exe")]) or v.get()),2)
    addresses = ["0.0.0.0", "127.0.0.1"]
    for interface in psutil.net_if_addrs().values():
        for address in interface:
            if address.family in (2, 23, 10) and "%" not in address.address:
                addresses.append(address.address)
    tailscale = next((a for a in addresses if a.startswith("100.") and a.split(".")[1].isdigit() and 64 <= int(a.split(".")[1]) <= 127), "127.0.0.1")
    bind = field(panel,3,"Bind IP",settings.get("bind_v3","0.0.0.0"))
    ttk.Combobox(panel,textvariable=bind,values=list(dict.fromkeys(addresses))).grid(row=3,column=1,sticky="ew",padx=8)
    port = field(panel,4,"Port",settings.get("port",47990))
    mode = field(panel,5,"Capture",settings.get("capture","auto"),("auto","wgc","window","desktop"))
    encoder = field(panel,14,"Encoder",settings.get("encoder","auto"),("auto","h264_amf","h264_nvenc","h264_qsv","libx264"))
    fingerprint = field(panel,6,"Fingerprint")
    pin = field(panel,7,"Pairing PIN")
    status = tk.StringVar(value="Stopped")
    ttk.Label(panel,textvariable=status,wraplength=600).grid(row=8,column=0,columnspan=3,sticky="w",pady=8)
    state = {"server":None,"thread":None}
    events = queue.Queue()
    devices = tk.Listbox(panel,height=5,exportselection=False)
    devices.grid(row=12,column=0,columnspan=3,sticky="nsew",pady=8)
    panel.rowconfigure(12,weight=1)

    def start():
        if state["thread"] and state["thread"].is_alive():
            return
        try:
            e, c = Path(exe.get()), Path(cap.get() or exe.get())
            if any(not p.is_file() or p.suffix.lower() != ".exe" for p in (e,c)):
                raise ValueError("Select existing .exe files")
            n = int(port.get())
            if not 1 <= n <= 65535:
                raise ValueError("Invalid port")
            cert,key,fp = ensure_identity(directory)
            if find_ffmpeg() == "ffmpeg":
                import shutil
                if not shutil.which("ffmpeg"):
                    raise RuntimeError("FFmpeg missing. Run Install-FFmpeg.ps1 or install Gyan.FFmpeg")
            save_json(directory/"host.json",{"executable":str(e.resolve()),"capture_executable":str(c.resolve())})
            save_json(directory/"gui.json",{"bind_v3":bind.get(),"port":n,"capture":mode.get(),"encoder":encoder.get()})
            server = Server(directory,str(e),bind.get(),n,cert,key,True,capture_executable=str(c),capture_mode=mode.get(),encoder=encoder.get())
            state["server"] = server
            fingerprint.set(fp)
            pin.set(server.pin or "")
            status.set("Starting")
            def run():
                try:
                    server.serve()
                    events.put("Stopped")
                except Exception as exc:
                    events.put(str(exc))
            state["thread"] = threading.Thread(target=run,name="gui-host",daemon=True)
            state["thread"].start()
        except Exception as exc:
            messagebox.showerror("Host",str(exc))

    def stop():
        if state["server"]:
            state["server"].shutdown.set()
            state["server"].disconnect.set()

    def pair_pin():
        server = state["server"]
        if server and not server.shutdown.is_set():
            pin.set(server.new_pin())
        else:
            messagebox.showinfo("Host","Start the server first")

    def revoke():
        selected = devices.curselection()
        if not selected:
            return
        digest = devices.get(selected[0]).split()[0]
        data = load_json(directory/"devices.json",{})
        if digest in data:
            server = state["server"]
            if server:
                with server.auth_lock:
                    data = load_json(directory/"devices.json",{})
                    data.pop(digest,None)
                    save_json(directory/"devices.json",data)
            else:
                data.pop(digest,None)
                save_json(directory/"devices.json",data)

    def refresh():
        try:
            while True:
                status.set(events.get_nowait())
        except queue.Empty:
            pass
        server = state["server"]
        if server and state["thread"].is_alive():
            remaining = max(0,int(server.pin_expires-time.monotonic())) if server.pin else 0
            if not remaining:
                pin.set("")
            status.set(("Stopping" if server.shutdown.is_set() else server.status) +
                       (" | Client: "+server.active_ip if server.active_ip else " | No client") +
                       (f" | PIN: {remaining}s" if remaining else ""))
        current = tuple(devices.get(0,"end"))
        rows = tuple(digest+" "+str(info.get("name","")) for digest,info in load_json(directory/"devices.json",{}).items())
        if current != rows:
            devices.delete(0,"end")
            for row in rows:
                devices.insert("end",row)
        root.after(300,refresh)

    button(panel,9,"Start",start)
    button(panel,9,"Stop",stop,1)
    button(panel,9,"New PIN",pair_pin,2)
    button(panel,10,"Copy fingerprint",lambda: (root.clipboard_clear(),root.clipboard_append(fingerprint.get())))
    button(panel,10,"Disconnect client",lambda: state["server"].disconnect.set() if state["server"] else None,1)
    button(panel,10,"Revoke device",revoke,2)
    button(panel,11,"Open logs",lambda: os.startfile(str(directory)))
    button(panel,11,"Host IPs",lambda: messagebox.showinfo("Host IPs", "\n".join(addresses[1:])),1)
    def close():
        stop()
        if state["thread"] and state["thread"].is_alive():
            root.after(100,close)
        else:
            root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    refresh()
    root.mainloop()


def client_gui():
    from client.main import pair, probe, resolve_profile
    from argparse import Namespace
    directory = Path.home() / "DesktopRemotePlayClient"
    configure_logging(directory,"client")
    settings = load_json(directory/"gui.json",{})
    root,panel = shell("Desktop Remote Play Client")
    host = field(panel,1,"Host IP / name",settings.get("host",""))
    port = field(panel,2,"Port",settings.get("port",47990))
    fingerprint = field(panel,3,"Fingerprint")
    pin = field(panel,4,"PIN",secret=True)
    size = field(panel,5,"Resolution",settings.get("size","720p"),("480p","720p","1080p","1440p"))
    fps = field(panel,6,"FPS",settings.get("fps_v3","30"),("30","60","90","120"))
    mbps = field(panel,7,"Bitrate (Mbps)",settings.get("mbps_v3","6"))
    full = tk.BooleanVar(value=settings.get("fullscreen",False))
    ttk.Checkbutton(panel,text="Start fullscreen",variable=full).grid(row=8,column=1,sticky="w")
    status = tk.StringVar(value="Ready")
    ttk.Label(panel,textvariable=status,wraplength=600).grid(row=9,column=0,columnspan=3,sticky="w",pady=12)
    events = queue.Queue()
    state = {"worker":None,"viewer":None}
    saved = tk.Listbox(panel,height=6,exportselection=False)
    saved.grid(row=13,column=0,columnspan=3,sticky="nsew")
    panel.rowconfigure(13,weight=1)

    def reload():
        saved.delete(0,"end")
        for key in load_json(directory/"clients.json",{}):
            saved.insert("end",key)

    def select(_):
        if saved.curselection():
            key = saved.get(saved.curselection()[0])
            h,p = key.rsplit(":",1)
            host.set(h)
            port.set(p)
            fingerprint.set(load_json(directory/"clients.json",{})[key]["fingerprint"])
    saved.bind("<<ListboxSelect>>",select)

    def args():
        n = int(port.get())
        if not host.get().strip() or not 1 <= n <= 65535:
            raise ValueError("Enter host and valid port")
        return Namespace(host=host.get().strip(),port=n,fingerprint=fingerprint.get().strip(),pin=pin.get(),data=directory)

    def operation(fn):
        if state["worker"] and state["worker"].is_alive():
            return
        try:
            a = args()
        except Exception as exc:
            messagebox.showerror("Client",str(exc))
            return
        status.set("Connecting")
        def run():
            try:
                fn(a)
                events.put(("OK",True))
            except Exception as exc:
                events.put((str(exc),False))
        state["worker"] = threading.Thread(target=run,daemon=True)
        state["worker"].start()

    def play():
        if state["viewer"] and state["viewer"].poll() is None:
            return
        try:
            a = args()
            require_ffmpeg()
            if not resolve_profile(directory,a.host,a.port,a.fingerprint or None):
                raise ValueError("Pair first")
            rate = int(mbps.get())
            if not 2 <= rate <= 50:
                raise ValueError("Bitrate must be 2–50 Mbps")
            save_json(directory/"gui.json",{"host":a.host,"port":a.port,"size":size.get(),"fps_v3":fps.get(),"mbps_v3":rate,"fullscreen":full.get()})
            command = [sys.executable] if getattr(sys,"frozen",False) else [sys.executable,"-m","client.main"]
            command += ["play","--host",a.host,"--port",str(a.port),"--size",size.get(),"--fps",fps.get(),"--mbps",str(rate)]
            if a.fingerprint:
                command += ["--fingerprint",a.fingerprint]
            if full.get():
                command.append("--fullscreen")
            cancel = Path(tempfile.gettempdir()) / ("drp-"+uuid.uuid4().hex+".stop")
            state["cancel"] = cancel
            command += ["--cancel-file",str(cancel)]
            state["viewer"] = subprocess.Popen(command,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            status.set("Playback window open")
        except Exception as exc:
            messagebox.showerror("Client",str(exc))

    def disconnect():
        viewer = state["viewer"]
        if viewer and viewer.poll() is None:
            state["cancel"].touch()

    def refresh():
        try:
            while True:
                message,ok = events.get_nowait()
                status.set(message)
                if ok:
                    pin.set("")
                    reload()
        except queue.Empty:
            pass
        viewer = state["viewer"]
        if viewer and viewer.poll() is not None:
            status.set("Playback ended (code "+str(viewer.returncode)+")")
            state["viewer"] = None
            state["cancel"].unlink(missing_ok=True)
        root.after(250,refresh)

    button(panel,10,"Test",lambda: operation(probe))
    button(panel,10,"Pair",lambda: operation(pair),1)
    button(panel,10,"Play",play,2)
    button(panel,11,"Disconnect",disconnect)
    button(panel,11,"Open logs",lambda: os.startfile(str(directory)),1)
    button(panel,11,"FFmpeg",lambda: messagebox.showinfo("FFmpeg",find_ffmpeg()),2)
    root.protocol("WM_DELETE_WINDOW",lambda: (disconnect(),root.destroy()))
    reload()
    refresh()
    root.mainloop()
