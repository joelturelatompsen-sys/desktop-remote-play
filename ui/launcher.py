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

from core.diagnostics import configure_logging, find_ffmpeg, require_ffmpeg, memory_status
from core.quality import LABELS, RATES, FPS
from security.identity import ensure_identity, load_json, save_json


def shell(title):
    root = tk.Tk()
    root.title(title+" — v0.5")
    root.geometry("850x790")
    root.minsize(690, 520)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TButton",padding=5)
    style.configure("TLabel",font=("Segoe UI",10))
    style.configure("TEntry",padding=3)
    style.configure("TCombobox",padding=3)
    container = ttk.Frame(root)
    container.pack(fill="both",expand=True)
    canvas = tk.Canvas(container,highlightthickness=0)
    scrollbar = ttk.Scrollbar(container,orient="vertical",command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right",fill="y")
    canvas.pack(side="left",fill="both",expand=True)
    panel = ttk.Frame(canvas,padding=15)
    window = canvas.create_window((0,0),window=panel,anchor="nw")
    panel.bind("<Configure>",lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>",lambda event: canvas.itemconfigure(window,width=event.width))
    root.bind("<MouseWheel>",lambda event: canvas.yview_scroll(-int(event.delta/120),"units"))
    panel.columnconfigure(1, weight=1)
    ttk.Label(panel, text=title+"  |  v0.5", font=("Segoe UI", 17, "bold")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0,14))
    return root, panel


def field(panel, row, label, value="", options=None, secret=False):
    var = tk.StringVar(value=str(value))
    ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", pady=4)
    widget = ttk.Combobox(panel, textvariable=var, values=options, state="readonly") if options else ttk.Entry(panel, textvariable=var, show="*" if secret else "")
    widget.grid(row=row, column=1, sticky="ew", padx=8, pady=4)
    return var

def preset(panel,row,label,stored):
    return field(panel,row,label,LABELS.get(stored,LABELS["720p"]),tuple(LABELS.values()))

def size_key(var):
    return next(k for k,v in LABELS.items() if v == var.get())

def gui_check(role):
    import logging
    with tempfile.TemporaryDirectory() as tmp:
        try:
            if role == "host":
                host_gui(Path(tmp),smoke=True)
            else:
                client_gui(Path(tmp),smoke=True)
        finally:
            logging.shutdown()
    print("Full Tk panel smoke test OK: "+role)

def button(panel, row, text, command, column=0):
    widget = ttk.Button(panel,text=text,command=command)
    widget.grid(row=row,column=column,sticky="ew",padx=3,pady=4)
    return widget


def host_gui(directory=None,smoke=False):
    import psutil
    from network.server import Server
    directory = directory or Path.home() / "DesktopRemotePlay"
    configure_logging(directory, "host")
    config = load_json(directory / "host.json", {})
    settings = load_json(directory / "gui.json", {})
    root, panel = shell("Desktop Remote Play Host")
    exe = field(panel, 1, "Executável do jogo", config.get("executable", ""))
    cap = field(panel, 2, "Executável de captura", config.get("capture_executable", ""))
    for row, var in ((1,exe),(2,cap)):
        button(panel,row,"Procurar",lambda v=var: v.set(filedialog.askopenfilename(filetypes=[("Windows executable","*.exe")]) or v.get()),2)
    addresses = ["0.0.0.0", "127.0.0.1"]
    for interface in psutil.net_if_addrs().values():
        for address in interface:
            if address.family in (2, 23, 10) and "%" not in address.address:
                addresses.append(address.address)
    bind = tk.StringVar(value=settings.get("bind_v3","0.0.0.0"))
    ttk.Label(panel,text="IP de escuta").grid(row=3,column=0,sticky="w")
    ttk.Combobox(panel,textvariable=bind,values=list(dict.fromkeys(addresses))).grid(row=3,column=1,sticky="ew",padx=8)
    port = field(panel,4,"Porta TCP",settings.get("port",47990))
    mode = field(panel,5,"Método de captura",settings.get("capture","auto"),("auto","wgc","window","desktop"))
    encoder = field(panel,14,"Codificador H.264",settings.get("encoder","auto"),("auto","h264_amf","h264_nvenc","h264_qsv","libx264"))
    max_size = preset(panel,15,"Resolução máxima",settings.get("max_size","1080p"))
    max_fps = field(panel,16,"FPS máximo",settings.get("max_fps",60),tuple(map(str,FPS)))
    max_mbps = field(panel,17,"Bitrate máximo (Mbps)",settings.get("max_mbps",20))
    audio_enabled = tk.BooleanVar(value=settings.get("audio_enabled",True))
    ttk.Checkbutton(panel,text="Transmitir som do sistema (todos os aplicativos)",variable=audio_enabled).grid(row=20,column=0,columnspan=3,sticky="w")
    mem = tk.StringVar()
    ttk.Label(panel,textvariable=mem,wraplength=760).grid(row=18,column=0,columnspan=3,sticky="w")
    stream = tk.StringVar()
    ttk.Label(panel,textvariable=stream,wraplength=760).grid(row=19,column=0,columnspan=3,sticky="w")
    fingerprint = field(panel,6,"Fingerprint SHA-256")
    pin = field(panel,7,"PIN de pareamento")
    status = tk.StringVar(value="Parado")
    ttk.Label(panel,textvariable=status,wraplength=600).grid(row=8,column=0,columnspan=3,sticky="w",pady=8)
    state = {"server":None,"thread":None}
    events = queue.Queue()
    devices = tk.Listbox(panel,height=3,exportselection=False)
    devices.grid(row=12,column=0,columnspan=3,sticky="nsew",pady=8)
    panel.rowconfigure(12,weight=1)
    ttk.Label(panel,text="Dispositivos autorizados (lista acima)").grid(row=13,column=0,sticky="w")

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
            limit = int(max_mbps.get())
            if not 2 <= limit <= 50:
                raise ValueError("Bitrate máximo: 2–50 Mbps")
            cert,key,fp = ensure_identity(directory)
            if find_ffmpeg() == "ffmpeg":
                import shutil
                if not shutil.which("ffmpeg"):
                    raise RuntimeError("FFmpeg missing. Run Install-FFmpeg.ps1 or install Gyan.FFmpeg")
            save_json(directory/"host.json",{"executable":str(e.resolve()),"capture_executable":str(c.resolve())})
            save_json(directory/"gui.json",{"bind_v3":bind.get(),"port":n,"capture":mode.get(),"encoder":encoder.get(),"max_size":size_key(max_size),"max_fps":int(max_fps.get()),"max_mbps":limit,"audio_enabled":audio_enabled.get()})
            server = Server(directory,str(e),bind.get(),n,cert,key,True,capture_executable=str(c),capture_mode=mode.get(),encoder=encoder.get(),max_size=size_key(max_size),max_fps=int(max_fps.get()),max_mbps=limit,audio_enabled=audio_enabled.get())
            state["server"] = server
            fingerprint.set(fp)
            pin.set(server.pin or "")
            status.set("Starting")
            def run():
                try:
                    server.serve()
                    events.put("Parado")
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
            messagebox.showinfo("Host","Inicie o Host primeiro")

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
        if server:
            info = dict(server.stream_info)
            stream.set("Vídeo: "+(" | ".join(f"{k}: {v}" for k,v in info.items()) if info else "sem transmissão"))
        m = memory_status()
        commit = m["commit_available"]
        mem.set(f"RAM disponível: {m['ram_available']/1024**3:.1f} GB | Commit livre: "+(f"{commit/1024**3:.1f} GB" if commit is not None else "N/D"))
        current = tuple(devices.get(0,"end"))
        rows = tuple(digest+" "+str(info.get("name","")) for digest,info in load_json(directory/"devices.json",{}).items())
        if current != rows:
            devices.delete(0,"end")
            for row in rows:
                devices.insert("end",row)
        root.after(300,refresh)

    button(panel,9,"Iniciar Host",start)
    button(panel,9,"Parar Host",stop,1)
    button(panel,9,"Novo PIN",pair_pin,2)
    button(panel,10,"Copiar fingerprint",lambda: (root.clipboard_clear(),root.clipboard_append(fingerprint.get())))
    button(panel,10,"Desconectar cliente",lambda: state["server"].disconnect.set() if state["server"] else None,1)
    button(panel,10,"Revogar dispositivo",revoke,2)
    button(panel,11,"Abrir logs",lambda: os.startfile(str(directory)))
    button(panel,11,"IPs do Host",lambda: messagebox.showinfo("IPs do Host", "\n".join(addresses[1:])),1)
    button(panel,11,"Copiar PIN",lambda: (root.clipboard_clear(),root.clipboard_append(pin.get())),2)
    def close():
        stop()
        if state["thread"] and state["thread"].is_alive():
            root.after(100,close)
        else:
            root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    refresh()
    if smoke:
        assert size_key(max_size) == "1080p"
        root.update_idletasks()
        root.destroy()
        return
    root.mainloop()


def client_gui(directory=None,smoke=False):
    from client.main import pair, probe, resolve_profile
    from argparse import Namespace
    directory = directory or Path.home() / "DesktopRemotePlayClient"
    configure_logging(directory,"client")
    settings = load_json(directory/"gui.json",{})
    root,panel = shell("Desktop Remote Play Client")
    host = field(panel,1,"IP / nome do Host",settings.get("host",""))
    port = field(panel,2,"Porta TCP",settings.get("port",47990))
    fingerprint = field(panel,3,"Fingerprint SHA-256")
    pin = field(panel,4,"PIN",secret=True)
    size = preset(panel,5,"Qualidade de vídeo",settings.get("size","720p"))
    fps = field(panel,6,"FPS",settings.get("fps_v3","30"),("30","60","90","120"))
    mbps = field(panel,7,"Bitrate (Mbps)",settings.get("mbps_v3","6"))
    def recommend(*_):
        mbps.set(str(RATES[size_key(size)]))
    size.trace_add("write",recommend)
    full = tk.BooleanVar(value=settings.get("fullscreen",False))
    stats = tk.BooleanVar(value=settings.get("stats",True))
    ttk.Checkbutton(panel,text="Estatísticas de vídeo",variable=stats).grid(row=8,column=2,sticky="w")
    ttk.Checkbutton(panel,text="Tela cheia",variable=full).grid(row=8,column=1,sticky="w")
    audio = tk.BooleanVar(value=settings.get("audio",True))
    volume = tk.DoubleVar(value=settings.get("volume",100))
    ttk.Checkbutton(panel,text="Receber áudio do Host",variable=audio).grid(row=14,column=0,columnspan=2,sticky="w")
    ttk.Label(panel,text="Volume (%)").grid(row=15,column=0,sticky="w")
    tk.Scale(panel,from_=0,to=100,orient="horizontal",resolution=1,variable=volume).grid(row=15,column=1,sticky="ew")
    status = tk.StringVar(value="Pronto")
    ttk.Label(panel,textvariable=status,wraplength=600).grid(row=9,column=0,columnspan=3,sticky="w",pady=12)
    events = queue.Queue()
    state = {"worker":None,"viewer":None}
    saved = tk.Listbox(panel,height=6,exportselection=False)
    ttk.Label(panel,text="Hosts pareados").grid(row=12,column=0,sticky="w")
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
        address = host.get().strip()
        fp = fingerprint.get().strip()
        if not fp:
            profile = resolve_profile(directory,address,n)
            if profile:
                fp = profile["fingerprint"]
                fingerprint.set(fp)
        return Namespace(host=address,port=n,fingerprint=fp,pin=pin.get(),data=directory)

    def operation(fn):
        if state["worker"] and state["worker"].is_alive():
            return
        try:
            a = args()
        except Exception as exc:
            messagebox.showerror("Client",str(exc))
            return
        status.set("Conectando")
        def run():
            try:
                fn(a)
                events.put(("Operação concluída",True))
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
                raise ValueError("Pareie primeiro")
            rate = int(mbps.get())
            if not 2 <= rate <= 50:
                raise ValueError("Bitrate must be 2–50 Mbps")
            save_json(directory/"gui.json",{"host":a.host,"port":a.port,"size":size_key(size),"stats":stats.get(),"fps_v3":fps.get(),"mbps_v3":rate,"fullscreen":full.get(),"audio":audio.get(),"volume":int(volume.get())})
            command = [sys.executable] if getattr(sys,"frozen",False) else [sys.executable,"-m","client.main"]
            command += ["play","--host",a.host,"--port",str(a.port),"--size",size_key(size),"--fps",fps.get(),"--mbps",str(rate)]
            if a.fingerprint:
                command += ["--fingerprint",a.fingerprint]
            if full.get():
                command.append("--fullscreen")
            if not audio.get():
                command.append("--no-audio")
            command += ["--volume",str(int(volume.get()))]
            cancel = Path(tempfile.gettempdir()) / ("drp-"+uuid.uuid4().hex+".stop")
            state["cancel"] = cancel
            status_path = cancel.with_suffix(".json")
            state["status_path"] = status_path
            command += ["--cancel-file",str(cancel),"--status-file",str(status_path)]
            if stats.get():
                command.append("--stats")
            state["viewer"] = subprocess.Popen(command,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            status.set("Abrindo transmissão")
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
        if viewer and viewer.poll() is None:
            try:
                data = load_json(state["status_path"],{})
                if data:
                    info = data.get("ready",{})
                    rtt = data.get("rtt")
                    status.set(f"{data.get('status')} | {info.get('width','?')}×{info.get('height','?')} | {info.get('fps','?')} FPS | {info.get('encoder','?')} | RTT: {round(rtt) if rtt is not None else 'N/D'} ms | Áudio: {info.get('audio_status','N/D')} | Reconexões: {data.get('reconnects',0)}")
            except OSError:
                pass
        if viewer and viewer.poll() is not None:
            status.set("Playback ended (code "+str(viewer.returncode)+")")
            state["viewer"] = None
            state["cancel"].unlink(missing_ok=True)
            state["status_path"].unlink(missing_ok=True)
        root.after(250,refresh)

    button(panel,10,"Testar conexão",lambda: operation(probe))
    button(panel,10,"Parear",lambda: operation(pair),1)
    button(panel,10,"Jogar",play,2)
    button(panel,11,"Desconectar",disconnect)
    button(panel,11,"Abrir logs",lambda: os.startfile(str(directory)),1)
    button(panel,11,"FFmpeg",lambda: messagebox.showinfo("FFmpeg",find_ffmpeg()),2)
    def close():
        disconnect()
        if state["viewer"] and state["viewer"].poll() is None:
            root.after(200,close)
        else:
            root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    reload()
    refresh()
    if smoke:
        size.set(LABELS["1080p"])
        assert size_key(size) == "1080p" and mbps.get() == "12"
        root.update_idletasks()
        root.destroy()
        return
    root.mainloop()
