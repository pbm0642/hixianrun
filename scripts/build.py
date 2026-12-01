#!/usr/bin/env python3
"""
Hi小润 v1.3.4 — WebView 底部 inset 修补构建脚本

做的事只有一件：
  把 Lua/f;->O(Landroid/view/Window;Z)V 里那个布尔参数强制为 true，
  使窗口 setDecorFitsSystemWindows 生效，让系统为内容区让出导航栏高度。

最终 APK 是从**原包**重组的：除 classes.dex 外所有条目逐字节照抄原包，
旧签名文件全部剥除，因此除了那一行 smali，不会带入任何其它改动。

用法（由 GitHub Actions 调用）：
  python3 scripts/build.py
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
OUT = ROOT / "out"

# ── 固定参数 ────────────────────────────────────────────────────────────────
APK_URL = "https://apk.feiniu.com/aistore/AiStore.apk"
EXPECTED_SHA256 = "e62c42e0f4148dc101e9e76665339cc735bc9c23d576d1c144e460df0333c5aa"
EXPECTED_VERSION = "1.3.4"

TARGET_SMALI = "ua/f.smali"                 # smali/ua/f.smali
TARGET_METHOD_SIG = "O(Landroid/view/Window;Z)V"
PATCH_LINE = "    const/4 p1, 0x1             # 强制 decorFits = true（补丁）"

# 已经失效的签名文件，重组时必须剥掉，否则与新签名冲突
SIG_SUFFIXES = (".SF", ".RSA", ".DSA", ".EC", ".MF")


def log(msg):
    print(msg, flush=True)


def run(cmd, **kw):
    log("$ " + " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


# ── 1. 取包 ─────────────────────────────────────────────────────────────────
def fetch():
    WORK.mkdir(parents=True, exist_ok=True)
    apk = WORK / "original.apk"

    local = ROOT / "AiStore.apk"
    if local.exists():
        log(f"使用仓库内自带的 {local.name}")
        shutil.copy2(local, apk)
    else:
        log(f"从官网下载：{APK_URL}")
        run(["curl", "-L", "--fail", "--retry", "3", "--max-time", "600",
             "-o", apk, APK_URL])

    h = hashlib.sha256()
    with open(apk, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    got = h.hexdigest()
    log(f"APK SHA256 = {got}")

    if got != EXPECTED_SHA256:
        log("")
        log("!! 下载到的包和预期不一致 —— 官网可能已发布新版本。")
        log(f"!! 预期 {EXPECTED_SHA256}")
        log(f"!! 实得 {got}")
        log("!! 已中止。新版本需要重新做定位分析，不要盲目套用旧补丁。")
        sys.exit(1)
    log("SHA256 校验通过 ✓")
    return apk


# ── 2. apktool 解码 ─────────────────────────────────────────────────────────
def decode(apk):
    src = WORK / "src"
    if src.exists():
        shutil.rmtree(src)
    run(["apktool", "d", "-f", "--no-debug-info", "-o", src, apk])
    return src


# ── 3. 打补丁 ───────────────────────────────────────────────────────────────
def patch(src):
    target = src / "smali" / TARGET_SMALI
    if not target.exists():
        # 兜底：在 smali/ 与 smali_classes2/ 里找同名文件
        cands = list(src.glob(f"smali*/{TARGET_SMALI}"))
        if not cands:
            log(f"!! 找不到 {TARGET_SMALI}，中止")
            sys.exit(1)
        target = cands[0]

    lines = target.read_text(encoding="utf-8").splitlines()

    starts = [i for i, ln in enumerate(lines)
              if ln.lstrip().startswith(".method") and TARGET_METHOD_SIG in ln]
    if not starts:
        log(f"!! 目标方法 {TARGET_METHOD_SIG} 未找到，中止")
        sys.exit(1)
    if len(starts) > 1:
        log(f"!! 目标方法出现 {len(starts)} 次，不确定改哪个，中止")
        for i in starts:
            log("   ", lines[i].strip())
        sys.exit(1)

    start = starts[0]
    insert_at = None
    ann_depth = 0
    for j in range(start + 1, len(lines)):
        s = lines[j].strip()
        if s.startswith(".end method"):
            break
        if s.startswith(".annotation"):
            ann_depth += 1
            continue
        if s.startswith(".end annotation"):
            ann_depth = max(0, ann_depth - 1)
            continue
        if ann_depth > 0:               # 注解块内部，绝不能插
            continue
        if not s:                       # 空行
            continue
        if s.startswith("."):           # .registers / .locals / .param / .line / .prologue …
            continue
        if s.endswith(":"):             # 标签
            continue
        insert_at = j                   # 第一条真实指令
        break

    if insert_at is None:
        log("!! 方法体为空，无法插入，中止")
        sys.exit(1)

    lines.insert(insert_at, PATCH_LINE)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    log(f"已在 {target.relative_to(src)} 的 {TARGET_METHOD_SIG} 开头插入补丁：")
    for k in range(max(0, insert_at - 4), min(len(lines), insert_at + 4)):
        mark = ">>" if k == insert_at else "  "
        log(f"  {mark} {lines[k]}")
    return src


# ── 4. apktool 回编，只取 classes.dex ───────────────────────────────────────
def rebuild(src):
    built = WORK / "built.apk"
    if built.exists():
        built.unlink()
    run(["apktool", "b", "-o", built, src])

    with zipfile.ZipFile(built) as z:
        dexes = [n for n in z.namelist() if re.fullmatch(r"classes\d*\.dex", n)]
        log(f"回编产物里的 dex: {dexes}")
        patched = {n: z.read(n) for n in dexes}
    return patched


# ── 5. 从原包重组，只换 dex ─────────────────────────────────────────────────
def repack(apk, patched_dex):
    OUT.mkdir(parents=True, exist_ok=True)
    final = OUT / "unfigned.apk"

    with zipfile.ZipFile(apk) as zin, zipfile.ZipFile(final, "w", zipfile.ZIP_DEFLATED) as zout:
        written = set()
        for info in zin.infolist():
            name = info.filename
            if name.startswith("META-INF/") and name.endswith(SIG_SUFFIXES):
                continue                                    # 剥旧签名
            if re.fullmatch(r"classes\d*\.dex", name):
                data = patched_dex.get(name)
                if data is None:
                    log(f"!! 回编产物缺少 {name}，中止")
                    sys.exit(1)
                zout.writestr(info, data)
                written.add(name)
                continue
            zout.writestr(info, zin.read(name))

        for name, data in patched_dex.items():
            if name not in written:
                log(f"!! 原包没有 {name}，跳过（不新增文件）")

    log(f"重组完成：{final}  ({final.stat().st_size:,} 字节)")
    return final


# ── 6. 对齐 + 签名 + 校验 ───────────────────────────────────────────────────
def build_tools():
    homes = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
             "/usr/local/lib/android/sdk", str(Path.home() / "Android/Sdk")]
    for home in homes:
        if not home:
            continue
        bt = Path(home) / "build-tools"
        if bt.is_dir():
            versions = sorted([p for p in bt.iterdir() if (p / "apksigner").exists()],
                              key=lambda p: [int(x) for x in re.findall(r"\d+", p.name)],
                              reverse=True)
            if versions:
                log(f"build-tools: {versions[0]}")
                return versions[0]
    log("!! 找不到 Android build-tools（需要 zipalign / apksigner）")
    sys.exit(1)


def sign_and_verify(apk):
    bt = build_tools()
    zipalign = bt / "zipalign"
    apksigner = bt / "apksigner"
    keystore = WORK / "ci.jks"
    store_pass = "ci-build-only"

    if not keystore.exists():
        log("生成一次性签名密钥（仅用于本次 CI 构建）")
        run(["keytool", "-genkeypair", "-keystore", keystore, "-storepass", store_pass,
             "-keypass", store_pass, "-alias", "ci", "-keyalg", "RSA", "-keysize", "2048",
             "-validity", "3650", "-dname", "CN=Local CI Build"])

    aligned = OUT / "aligned.apk"
    run([zipalign, "-f", "4", apk, aligned])

    signed = OUT / "AiStore-1.3.4-decorfix.apk"
    if signed.exists():
        signed.unlink()
    run([apksigner, "sign", "--ks", keystore, "--ks-pass", f"pass:{store_pass}",
         "--key-pass", f"pass:{store_pass}", "--ks-key-alias", "ci",
         "--out", signed, aligned])
    run([apksigner, "verify", "--print-certs", signed])

    aapt2 = bt / "aapt2"
    if aapt2.exists():
        out = subprocess.run([aapt2, "dump", "badging", signed],
                             capture_output=True, text=True).stdout
        pkg = re.search(r"package: name='([^']+)' versionCode='([^']+)' versionName='([^']+)'", out)
        if pkg:
            log(f"成品: {pkg.group(1)}  versionCode={pkg.group(2)}  versionName={pkg.group(3)}")
            if pkg.group(3) != EXPECTED_VERSION:
                log(f"!! 注意：版本号是 {pkg.group(3)}，预期 {EXPECTED_VERSION}")

    log(f"成品大小: {signed.stat().st_size:,} 字节")
    log(f"成品路径: {signed}")
    return signed


def main():
    log("=" * 60)
    log("Hi小润 decorFits 补丁构建")
    log("=" * 60)
    apk = fetch()
    src = decode(apk)
    patch(src)
    patched = rebuild(src)
    final = repack(apk, patched)
    sign_and_verify(final)
    log("\n全部完成。")


if __name__ == "__main__":
    main()
