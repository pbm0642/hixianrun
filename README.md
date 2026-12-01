# Hi小润 v1.3.4 · WebView 底部 inset 修补

把 Hi小润里 WebView 页面的底部输入栏从外壳导航栏后面"救"出来。

构建全程在 GitHub Actions 里跑，本机不需要任何 Android 环境。

---

## 改了什么

**一行 smali。**

`setDecorFitsSystemWindows` 在本包里只有一个调用链：

```
Lua/f;->O(Landroid/view/Window; Z)V     ← 唯一调用点
   ├─ Lh0/d;->h(Window, Z)
   └─ Lh0/d;->i(Window, Z)
```

补丁在 `Lua/f;->O` 方法开头插入 `const/4 p1, 0x1`，把传入的布尔值强制为 `true`。
系统随之会给内容区让出状态栏和导航栏的高度，WebView 视口变矮，
页面里那些按 `vh` / 百分比计算的输入栏就自动回到可视区内。

`O` 是 `static` 方法，签名 `(Window, Z)V`，所以布尔参数是 `p1`（不是 `p2`）。

**为什么确定这个方向是对的**：`O` 一共有四个调用点，其中 `Le/q`、`Le/r`、`Le/t`
三处都紧挨着 `const/4 vX, 0`，也就是明确传入 `false` —— App 主动开了 edge-to-edge，
把内容铺到系统栏底下，但没给 WebView 做底部让位。

**为什么这样能一次修好所有页面**：输入栏是 H5 页面自己按 WebView 视口算高度的，
页面有好几个、CSS 各写各的。改外壳视口一次，所有页面同时正确，以后新加的页面也对。

---

## 目录结构

```
.
├── .github/
│   └── workflows/
│       └── build.yml          # CI 流水线
├── scripts/
│   └── build.py               # 取包 → 解码 → 打补丁 → 回编 → 重组 → 签名
├── README.md
└── .gitignore
```

> `.github` 是隐藏目录，从压缩包解压后请确认它一起被提交了，否则 Actions 不会触发。

---

## 用法

1. 新建一个 **private** 仓库，把本目录内容推上去
2. 仓库 → Actions → 左侧 `build-decorfix` → **Run workflow**
3. 约 5~10 分钟后，在运行详情页底部 **Artifacts** 下载 `AiStore-1.3.4-decorfix`

### 包从哪来

默认由 CI 从官网下载 `https://apk.feiniu.com/aistore/AiStore.apk`，
并校验 SHA256 必须是：

```
e62c42e0f4148dc101e9e76665339cc735bc9c23d576d1c144e460df0333c5aa
```

**对不上就直接中止**——说明官网已经发了新版本，而新版本的代码可能变了，
旧补丁不能盲套，需要重新定位。

如果 CI 拉不到国内 CDN，把官方 APK 放到仓库根目录并命名 `AiStore.apk`，
脚本会自动优先使用它（此时仓库体积会到 93MB，仍在 GitHub 单文件 100MB 限制内）。

---

## 成品的特点

- **只换了 `classes.dex`**：其它条目（资源、原生库、4 个 AI 模型、OCR 库）从原包**逐字节照抄**，
  连压缩方式都保持原样。apktool 回编时如果弄坏了资源，也影响不到成品。
- 旧签名文件（`META-INF/*.SF / .RSA / .MF`）已剥除。
- 签名是 **CI 里现场生成的一次性密钥**（`CN=Local CI Build`），不是官方签名。
- 版本号仍是 `1.3.4`（versionCode 1034000）。

---

## 装之前必须知道

**签名不同，不能覆盖安装。** 必须先在手机上卸载官方版，再装这个。
卸载会清空登录态和本地缓存，需要重新用钉钉授权 / 验证码登录。

**包里带阿里云 mPaaS 安全组件。** 如果它做了包完整性校验，装上可能直接闪退。
这一点无法离线判断，只能装了试。真崩了就是此路不通，只能回到"报给开发"。

**CI 只能证明"装配成功、签名有效"。** 输入栏到底有没有露出来，必须装机看。

**`decorFits=true` 影响的是整个窗口**，不只是底部。理论上系统消费 inset 之后，
App 自己的 `statusBarsPadding` 会读到 0，不会双重留白；但视觉上仍有细微变化的可能。

---

## 分析依据（留档）

| 检查项 | 结果 |
|---|---|
| 包名 / 版本 | `com.feiniu.aistore` / 1.3.4 (1034000) |
| 官方签名 SHA256 | `befa9de3…7ecb88`（本次成品不同） |
| WebView 容器 | `Ldf/*`（`com.rt.kmp.lib.web` 混淆后），工厂在 `Ldf/e` |
| 容器是否处理 inset | **没有**，一处都没有 |
| inset 相关代码 | `Lu5/*`、`Lh0/d`，但只作用于外壳，未传给 WebView |
| 补丁点 | `Lua/f;->O(Window, Z)`，全包唯一 |

---

## 想撤销

不用做任何事：卸载本成品，去官网重装官方版即可。
