SIZES = {"480p": (854,480), "720p": (1280,720), "1080p": (1920,1080), "1440p": (2560,1440), "2160p": (3840,2160)}
LABELS = {"480p":"854 × 480 — SD", "720p":"1280 × 720 — HD", "1080p":"1920 × 1080 — Full HD", "1440p":"2560 × 1440 — QHD", "2160p":"3840 × 2160 — 4K"}
RATES = {"480p":4,"720p":6,"1080p":12,"1440p":20,"2160p":35}
FPS = (30,60,90,120)

def negotiate(request, max_size="2160p", max_fps=120, max_mbps=50):
    if not isinstance(request,dict):
        request = {}
    size = request.get("size")
    if not isinstance(size,str) or size not in SIZES:
        size = "720p"
    if SIZES[size][0] > SIZES[max_size][0]:
        size = max_size
    fps = request.get("fps")
    fps = min(fps if type(fps) is int and fps in FPS else 30,max_fps)
    mbps = request.get("mbps")
    mbps = min(mbps if type(mbps) is int and 2 <= mbps <= 50 else 6,max_mbps)
    return (*SIZES[size],fps,mbps)
