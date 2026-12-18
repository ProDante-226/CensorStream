# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for udp_streamer.py (Windows, onedir)
# Build:  build.bat   (or:  python -m PyInstaller --noconfirm --clean udp_streamer.spec)
import os
import importlib.util

APP_NAME = "UDP_Streamer"
here = SPECPATH


def pkg_dir(name):
    spec = importlib.util.find_spec(name)
    if spec and spec.submodule_search_locations:
        return list(spec.submodule_search_locations)[0]
    return None


datas = []
binaries = []
hiddenimports = [
    "cv2",
    "numpy",
    "PIL",
    "PIL.ImageTk",
    "PIL._tkinter_finder",
    "customtkinter",
    "easyocr",
    "easyocr.model.vgg_model",
    "easyocr.model.model",
    "torch",
    "torchvision",
    "cuda.pathfinder",
]

# ---- الأيقونة (تُستخدم لملف exe ولنافذة البرنامج)
icon_path = os.path.join(here, "app.ico")
if os.path.isfile(icon_path):
    datas.append((icon_path, "."))
else:
    icon_path = None

# ---- مكتبات CUDA من حزم nvidia-* (cu13 / cudnn / cusparselt)
# نضعها بنفس ترتيب site-packages داخل _internal/nvidia/... حتى يجدها
# cuda.pathfinder (الذي يستخدمه PyTorch) كمجموعة كاملة، وبنفس المسارات
# التي يضيفها PyInstaller تلقائياً لبعضها (فتُدمج معها بدل تكرارها).
torch_dir = pkg_dir("torch")
nvidia_dir = os.path.join(os.path.dirname(torch_dir), "nvidia") if torch_dir else None
cuda_dll_count = 0
if nvidia_dir and os.path.isdir(nvidia_dir):
    for root, _dirs, files in os.walk(nvidia_dir):
        rel = os.path.relpath(root, nvidia_dir)
        for f in files:
            if f.lower().endswith(".dll"):
                binaries.append((os.path.join(root, f), os.path.join("nvidia", rel)))
                cuda_dll_count += 1
print(f"[spec] CUDA DLLs from nvidia-*: {cuda_dll_count}")

# ---- torchvision: الحزمة الحديثة تحمّل امتدادها C++ ديناميكياً (_C_stable.pyd) عبر
# torch.ops.load_library وليس كـ import عادي، لذلك PyInstaller لا يلتقطه تلقائياً.
# ننسخ ملفات .pyd و .dll الموجودة في جذر حزمة torchvision (بما فيها _C_stable.pyd).
torchvision_dir = pkg_dir("torchvision")
tv_count = 0
if torchvision_dir:
    for f in os.listdir(torchvision_dir):
        fp = os.path.join(torchvision_dir, f)
        if os.path.isfile(fp) and f.lower().endswith((".pyd", ".dll")):
            binaries.append((fp, "torchvision"))
            tv_count += 1
print(f"[spec] torchvision native files: {tv_count}")

a = Analysis(
    [os.path.join(here, "udp_streamer.py")],
    pathex=[here],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={"easyocr": {"lang_codes": ["en", "ar"]}},
    runtime_hooks=[],
    excludes=[
        "matplotlib",
        "IPython",
        "jupyter",
        "notebook",
        "pytest",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "wx",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_path,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_NAME,
)
