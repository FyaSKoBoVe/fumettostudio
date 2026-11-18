# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['effects.engine', 'ui.render_worker', 'ui.workers']
hiddenimports += collect_submodules('PySide6')

datas = [
    ('/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/fonts', 'assets/fonts'),
    ('/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/icon.png', 'assets'),
    ('/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/checkbox-check.svg', 'assets'),
    ('/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/stickers', 'assets/stickers'),
    ('/home/massimo/Massimo/ProgettiPython/FumettoStudio/core/builtin_templates.json', 'core'),
]
icc_dir = '/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/icc'
if os.path.isdir(icc_dir):
    datas.append((icc_dir, 'assets/icc'))

a = Analysis(
    ['/home/massimo/Massimo/ProgettiPython/FumettoStudio/main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='FumettoStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['/home/massimo/Massimo/ProgettiPython/FumettoStudio/assets/icon.png'],
)
