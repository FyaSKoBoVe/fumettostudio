# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['effects.engine', 'ui.render_worker', 'ui.workers']
hiddenimports += collect_submodules('PySide6')


a = Analysis(
    ['/home/massimo/.abacusai-bot/session-home/fumetto/main.py'],
    pathex=[],
    binaries=[],
    datas=[('/home/massimo/.abacusai-bot/session-home/fumetto/assets/fonts', 'assets/fonts'), ('/home/massimo/.abacusai-bot/session-home/fumetto/assets', 'assets')],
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
    [],
    exclude_binaries=True,
    name='FumettoStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['/home/massimo/.abacusai-bot/session-home/fumetto/assets/icon.png'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='FumettoStudio',
)
